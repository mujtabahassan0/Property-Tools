from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.apps import apps
from dateutil.relativedelta import relativedelta
import logging
import os
from property.models import Property
from auth_app.models import AllUser
from finance.models import *
from finance.services import FinancialForecastGenerator
from filesystem.models import FileSystem
from events.models import EventGeneratorMixin, Event
from decimal import Decimal
from datetime import timedelta

logger = logging.getLogger(__name__)

def get_forecast_model():
    return apps.get_model('forecast', 'Forecast')

def get_financial_forecast_model():
    return apps.get_model('forecast', 'FinancialForecast')


PAYMENT_STATUS_CHOICES = [
    ('paid', 'Paid'),
    ('unpaid', 'Unpaid'),
]

STATUS_CHOICES = [
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('upcoming', 'Upcoming'),
        ('renewed', 'Renewed'),
        ('deadline soon', 'Deadline Soon'),
        ('replaced', 'Replaced')
]

class PropertyTax(EventGeneratorMixin, models.Model):
    id = models.AutoField(primary_key=True)
    property_id = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='property_taxes')
    assessment_year = models.IntegerField(
        validators=[MinValueValidator(1900), MaxValueValidator(2100)]
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.00'))])
    due_date = models.DateField(null=True, blank=True)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='unpaid')
    _status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming', db_column='status')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    document_files = models.ManyToManyField(FileSystem, blank=True, related_name='property_tax_document_files')

    class Meta:
        db_table = 'property_tax'

    @property
    def documents(self):
        return self.document_files.all()

    @property
    def status(self):
        return self._status

    @status.setter
    def status(self, value):
        self._status = value

    def clean(self):
        if self.amount <= 0:
            raise ValidationError("Amount must be positive")

    def delete(self):
        try:
            # Delete all scan results and files
            PropertyTaxScanResult.objects.filter(
                file_id__in=FileSystem.objects.filter(
                    object_type='property_tax',
                    object_id=self.id
                ).values_list('id', flat=True)
            ).delete()

            for file in self.document_files.all():
                other_files = FileSystem.objects.filter(
                    file_path=file.file_path,
                    object_type='property_tax'
                ).exclude(id=file.id).count()

                if other_files == 0 and file.file_path and os.path.exists(str(file.file_path)):
                    try:
                        os.remove(str(file.file_path))
                    except Exception as e:
                        print(f"Error deleting file {file.file_path}: {str(e)}")

                file.delete()

            # Delete all financial forecasts for this tax and its forecasts
            from finance.models import FinancialForecast
            from property_taxes.models import PropertyTaxForecast, PropertyTaxForecastPeriod
            from django.db.models import Q

            FinancialForecast.objects.filter(
                Q(source_type='property_tax', source_id=self.id) |
                Q(source_type='property_tax_forecast', source_id__in=PropertyTaxForecast.objects.filter(original_property_tax=self).values_list('id', flat=True))
            ).delete()

            # Delete all forecast periods and forecasts for this tax
            tax_forecasts = PropertyTaxForecast.objects.filter(original_property_tax=self)
            for tf in tax_forecasts:
                PropertyTaxForecastPeriod.objects.filter(forecast=tf).delete()
            tax_forecasts.delete()

            # Defensive: Also delete orphaned forecasts for this property if any
            orphaned_forecasts = PropertyTaxForecast.objects.filter(property_id=self.property_id, original_property_tax__isnull=True)
            for tf in orphaned_forecasts:
                PropertyTaxForecastPeriod.objects.filter(forecast=tf).delete()
                FinancialForecast.objects.filter(source_type='property_tax_forecast', source_id=tf.id).delete()
            orphaned_forecasts.delete()

            super().delete()
        except Exception as e:
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole
        logger.info(f"Starting financial forecast generation for property tax ID: {self.id}")

        # Ensure required accounts exist for the user
        Account.ensure_required_accounts_exist(self.property_id.user.id)

        generator = FinancialForecastGenerator(self, 'property_tax')

        try:
            logger.info("Clearing existing forecasts")
            generator.clear_existing_forecasts()

            logger.info("Getting required accounts")
            required_roles = [AccountRole.CASH, AccountRole.PROPERTY_TAX]
            accounts = generator.get_required_accounts(required_roles)
            logger.info(f"Found accounts: {[(role.value, account.id) for role, account in accounts.items()]}")

            logger.info(f"Creating forecast entry for amount: {self.amount}, due date: {self.due_date}")
            generator.create_double_entry(
                date=self.due_date,
                description=f"Property tax payment for {self.assessment_year}",
                amount=self.amount,
                debit_account_id=accounts[AccountRole.PROPERTY_TAX].id,
                credit_account_id=accounts[AccountRole.CASH].id
            )

            logger.info("Successfully generated forecast entry")

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}", exc_info=True)
            raise

    def get_due_date_status(self):
        if not self.due_date:
            return 'upcoming'
            
        today = timezone.now().date()
        days_until_due = (self.due_date - today).days
        
        if days_until_due < 0:
            return 'overdue'
        elif days_until_due <= 30:  # Consider due soon if within 30 days
            return 'due_soon'
        else:
            return 'upcoming'

    def check_status(self):
        if not self.due_date:
            self._status = 'upcoming'
            return self._status
        today = timezone.now().date()
        days_until_due = (self.due_date - today).days
        if days_until_due < 0:
            self._status = 'expired'
        elif days_until_due <= 10:
            self._status = 'deadline soon'
        else:
            self._status = 'active'
        return self._status

    def save(self, *args, **kwargs):
        self.check_status()  # Update status before saving
        super().save(*args, **kwargs)

    def generate_events(self):
        """Generate events for property tax deadlines"""
        if not self.due_date:
            logger.warning(f"PropertyTax {self.id} has no due_date, cannot generate events")
            return

        # Create single property tax due event
        try:
            Event.objects.create(
                title=f'Property Tax Due - {self.property_id.address1} ({self.assessment_year})',
                description=f'Property tax payment due for assessment year {self.assessment_year}. Amount: ${self.amount}',
                event_date=self.due_date,
                event_type='property_tax_due',
                related_property=self.property_id,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=self.property_id.user,
            )
            logger.info(f"Created event: Property Tax Due for {self.due_date}")
        except Exception as e:
            logger.error(f"Error creating event for PropertyTax {self.id}: {e}")


class PropertyTaxScanResult(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    property_id = models.ForeignKey(Property, on_delete=models.CASCADE, null=True, blank=True)
    assessment_year = models.IntegerField(null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'property_tax_scan_result'

class PropertyTaxForecast(models.Model):
    id = models.AutoField(primary_key=True)
    base_forecast = models.ForeignKey('forecast.Forecast', on_delete=models.CASCADE)
    property_id = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='property_tax_forecasts')
    original_property_tax = models.ForeignKey('PropertyTax', on_delete=models.SET_NULL, null=True, blank=True, related_name='tax_forecasts')
    name = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    base_annual_tax = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = 'property_tax_forecast'

    def generate_forecast_periods(self):
        try:
            PropertyTaxForecastPeriod.objects.filter(forecast_id=self.id).delete()

            # Get the original property tax to determine the assessment year
            original_tax = self.original_property_tax
            if not original_tax:
                raise ValueError("Original property tax is required to generate forecast periods")

            # Start from the next assessment year after the original tax
            current_date = self.start_date
            current_tax = self.base_annual_tax
            annual_tax_increase = Decimal(str(self.base_forecast.annual_tax_increase or '0'))
            increase_factor = (annual_tax_increase / Decimal('100')) + Decimal('1')

            # Skip the first year since it's already being paid
            # Move to the next assessment year
            current_date = current_date + relativedelta(years=1)
            
            # Apply the first increase immediately for the next assessment year
            current_tax = current_tax * increase_factor

            # Track when to apply the next increase
            next_increase_date = current_date + relativedelta(years=1)

            while current_date <= self.end_date:
                # Apply increase if we've reached the next period
                if current_date >= next_increase_date:
                    current_tax = current_tax * increase_factor
                    next_increase_date = current_date + relativedelta(years=1)

                # If the current date is not the 1st of the month, adjust to the 1st of next month
                if current_date.day != 1:
                    current_date = (current_date + relativedelta(months=1)).replace(day=1)

                PropertyTaxForecastPeriod.objects.create(
                    forecast=self,
                    period_date=current_date,
                    projected_tax=current_tax.quantize(Decimal('0.01'))  # Round to 2 decimal places
                )

                # Move to next assessment year
                current_date = current_date + relativedelta(years=1)

        except Exception as e:
            logger.error(f"Error generating forecast periods: {str(e)}")
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            # Clear existing forecasts
            FinancialForecast.objects.filter(
                source_type='property_tax',
                source_id=self.id
            ).delete()

            # Get required accounts
            required_roles = [AccountRole.CASH, AccountRole.PROPERTY_TAX]
            accounts = Account.validate_required_accounts(
                self.property_id.user.id,
                required_roles
            )

            # Create forecasts for each period
            for period in self.forecast_periods.all():
                if period.projected_tax > 0:
                    # Create the expense entry
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Property tax payment for {period.period_date.strftime('%B %Y')} - {self.name}",
                        debit_amount=float(period.projected_tax),
                        credit_amount=0,
                        account=accounts[AccountRole.PROPERTY_TAX],
                        property=self.property_id,
                        source_type='property_tax',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

                    # Create the cash entry
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Property tax payment for {period.period_date.strftime('%B %Y')} - {self.name}",
                        debit_amount=0,
                        credit_amount=float(period.projected_tax),
                        account=accounts[AccountRole.CASH],
                        property=self.property_id,
                        source_type='property_tax',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

    def delete(self):
        FinancialForecast.objects.filter(
            source_type='property_tax',
            source_id=self.id
        ).delete()

        super().delete()

class PropertyTaxForecastPeriod(models.Model):
    id = models.AutoField(primary_key=True)
    forecast = models.ForeignKey(PropertyTaxForecast, on_delete=models.CASCADE, related_name='forecast_periods')
    period_date = models.DateField()
    projected_tax = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        db_table = 'property_tax_forecast_period'