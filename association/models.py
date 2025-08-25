from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from auth_app.models import AllUser
from property.models import Property
from finance.models import Account
from filesystem.models import FileSystem
from events.models import EventGeneratorMixin, Event
import os
from dateutil.relativedelta import relativedelta
from django.db.models import Q
from datetime import timedelta
import logging

logger = logging.getLogger(__name__)

class AssociationFee(EventGeneratorMixin, models.Model):
    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annually', 'Semi-Annually'),
        ('annually', 'Annually')
    ]
    
    HOA = 'HOA'
    CONDO = 'CONDO'
    OTHER = 'OTHER'

    FEE_TYPE_CHOICES = [
        (HOA, 'HOA'),
        (CONDO, 'Condo'),
        (OTHER, 'Other'),
    ]

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('upcoming', 'Upcoming'),
        ('deadline soon', 'Deadline Soon'),
        ('replaced', 'Replaced')
    ]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='association_fees')
    association = models.CharField(max_length=128)
    fee_type = models.CharField(
        max_length=50, 
        choices=FEE_TYPE_CHOICES, 
        default='OTHER',
        null=True,
        blank=True
    )    
    fee_amount = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming')
    is_active = models.BooleanField(default=False)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    document_files = models.ManyToManyField(
        FileSystem,
        related_name='association_fees',
        limit_choices_to={'object_type': 'association_fee'},
        blank=True
    )

    def clean(self):
        pass  # Removed validation for start_date/end_date since they do not exist

    def save(self, *args, **kwargs):
        # Only use fields that exist
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        try:
            # First delete all scan results
            AssociationScanResult.objects.filter(
                file_id__in=self.document_files.values_list('id', flat=True)
            ).delete()

            # Delete all files
            for file in self.document_files.all():
                if file.file_path and os.path.exists(file.file_path):
                    try:
                        os.remove(file.file_path)
                    except Exception as e:
                        print(f"Error deleting file {file.file_path}: {str(e)}")
                file.delete()

            # Delete all financial forecasts for this association fee (both actuals and forecasts)
            from finance.models import FinancialForecast
            FinancialForecast.objects.filter(
                Q(source_type='association_fee', source_id=self.id) |
                Q(source_type='association_fee_forecast', source_id__in=self.forecasts.values_list('id', flat=True))
            ).delete()

            # Delete all forecast periods and forecasts
            from association.models import AssociationFeeForecast, AssociationFeeForecastPeriod
            AssociationFeeForecastPeriod.objects.filter(
                forecast__in=self.forecasts.all()
            ).delete()
            self.forecasts.all().delete()

            # Defensive: Delete any remaining financial forecasts for this property's association fees
            if self.property:
                FinancialForecast.objects.filter(
                    property=self.property,
                    account__name='Association Fees'
                ).delete()

            super().delete(*args, **kwargs)
        except Exception as e:
            raise e

    def generate_financial_forecast(self):
        from association.models import AssociationFeeForecast
        from finance.models import FinancialForecast

        # Delete old forecasts for this fee
        old_forecasts = AssociationFeeForecast.objects.filter(original_fee=self)
        for forecast in old_forecasts:
            forecast.forecast_periods.all().delete()
            FinancialForecast.objects.filter(source_type='association_fee_forecast', source_id=forecast.id).delete()
        old_forecasts.delete()

        # Only proceed if all required fields are present
        if not self.start_date or not self.end_date or not self.fee_amount or not self.payment_frequency:
            return  # Not enough info to generate forecast

        # Calculate annual fee based on frequency
        freq_map = {
            'monthly': 12,
            'quarterly': 4,
            'semi_annually': 2,
            'annually': 1
        }
        periods_per_year = freq_map.get(self.payment_frequency, 12)
        base_annual_fee = float(self.fee_amount) * periods_per_year

        forecast = AssociationFeeForecast.objects.create(
            property=self.property,
            original_fee=self,
            name=f"{self.association} Fee Forecast",
            start_date=self.start_date,
            end_date=self.end_date,
            base_annual_fee=base_annual_fee,
            payment_frequency=self.payment_frequency,
            is_active=True

        )

        # Generate forecast periods
        forecast.generate_forecast_periods()

        # Generate financial forecast entries
        forecast.generate_financial_forecast()

    def create_actual_financial_entries(self):
        from finance.models import FinancialForecast, Account, AccountRole

        # Remove any previous actuals for this association fee
        FinancialForecast.objects.filter(
            source_type='association_fee',
            source_id=self.id,
            is_forecast=False
        ).delete()

        if not self.start_date or not self.end_date or not self.fee_amount or not self.payment_frequency:
            return

        accounts = Account.validate_required_accounts(
            self.property.user.id,
            [AccountRole.ASSOCIATION_FEES]
        )

        current_date = self.start_date
        while current_date <= self.end_date:
            FinancialForecast.objects.create(
                date=current_date,
                description=f"Actual association fee - {self.association}",
                debit_amount=self.fee_amount,
                credit_amount=0,
                account=accounts[AccountRole.ASSOCIATION_FEES],
                property=self.property,
                source_type='association_fee',
                source_id=self.id,
                
                is_forecast=False
            )
            # Move to next period
            if self.payment_frequency == 'monthly':
                current_date += relativedelta(months=1)
            elif self.payment_frequency == 'quarterly':
                current_date += relativedelta(months=3)
            elif self.payment_frequency == 'semi_annually':
                current_date += relativedelta(months=6)
            elif self.payment_frequency == 'annually':
                current_date += relativedelta(years=1)
            else:
                break

    def generate_events(self):
        """Generate events for association fee deadlines"""
        if not self.end_date:
            logger.warning(f"AssociationFee {self.id} has no end_date, cannot generate events")
            return

        # Create single association fee due event
        try:
            Event.objects.create(
                title=f'Association Fee Due - {self.association}',
                description=f'Association fee due for {self.property.address1}',
                event_date=self.end_date,
                event_type='association_expiry',
                related_property=self.property,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=self.property.user,
            )
            logger.info(f"Created event: Association Fee Due for {self.end_date}")
        except Exception as e:
            logger.error(f"Error creating event for AssociationFee {self.id}: {e}")

class AssociationPayment(models.Model):
    STATUS_CHOICES = [
        ('upcoming', 'Upcoming'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue')
    ]

    association_fee = models.ForeignKey(AssociationFee, on_delete=models.CASCADE, related_name='payments')
    due_date = models.DateField()
    payment_amount = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_date = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=50, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class AssociationScanResult(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, null=True)
    association_name = models.CharField(max_length=128, null=True)
    fee_type = models.CharField(max_length=50, null=True)
    fee_amount = models.FloatField(null=True)
    payment_frequency = models.CharField(max_length=20, null=True)
    start_date = models.DateField(null=True)
    end_date = models.DateField(null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

class AssociationFeeForecast(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='association_fee_forecasts')
    original_fee = models.ForeignKey(AssociationFee, on_delete=models.SET_NULL, null=True, related_name='forecasts')
    name = models.CharField(max_length=128)
    start_date = models.DateField()
    end_date = models.DateField()
    base_annual_fee = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_frequency = models.CharField(max_length=20, choices=AssociationFee.PAYMENT_FREQUENCIES)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    base_forecast = models.ForeignKey('forecast.Forecast', on_delete=models.CASCADE, related_name='association_fee_forecasts', null=True, blank=True)

    def delete(self, *args, **kwargs):
        from finance.models import FinancialForecast
        from datetime import date
        # Delete all forecast periods
        AssociationFeeForecastPeriod.objects.filter(forecast=self).delete()
        # Delete all FinancialForecast entries for this forecast
        FinancialForecast.objects.filter(source_type='association_fee_forecast', source_id=self.id).delete()
        # Defensive: Delete any FinancialForecast for this property, for 'Association Fees', for all years >= forecast start year
        if self.start_date:
            FinancialForecast.objects.filter(
                property=self.property,
                account__name='Association Fees',
                date__year__gte=self.start_date.year
            ).delete()
        super().delete(*args, **kwargs)

    def generate_forecast_periods(self, annual_increase_percentage=0):
        try:
            self.forecast_periods.all().delete()

            # Ensure we have proper date objects
            current_date = self.start_date
            end_date = self.end_date
            current_fee = self.base_annual_fee

            # Get the original association fee to determine the period length
            original_fee = self.original_fee
            if not original_fee:
                raise ValueError("Original association fee is required to generate forecast periods")

            # Calculate period length in months based on original fee's start and end dates
            if original_fee.start_date and original_fee.end_date:
                # Calculate months between dates, treating partial months as full months
                period_months = (original_fee.end_date.year - original_fee.start_date.year) * 12 + \
                              (original_fee.end_date.month - original_fee.start_date.month)
                # If end date is in a different month than start date, add 1 to include both months
                if original_fee.end_date.month != original_fee.start_date.month:
                    period_months += 1
            else:
                # Fallback to payment frequency if dates not available
                payment_intervals = {
                    'monthly': 1,
                    'quarterly': 3,
                    'semi_annually': 6,
                    'annually': 12
                }
                period_months = payment_intervals.get(self.payment_frequency, 12)

            # Calculate payment amount based on frequency
            payment_intervals = {
                'monthly': 1,
                'quarterly': 3,
                'semi_annually': 6,
                'annually': 12
            }
            interval_months = payment_intervals[self.payment_frequency]

            # Apply the first increase immediately
            current_fee *= (1 + (annual_increase_percentage / 100))
            payment_amount = current_fee / (12 / interval_months)

            # Track when to apply the next increase
            next_increase_date = current_date + relativedelta(months=period_months)

            while current_date <= end_date:
                # Apply increase if we've reached the next period
                if current_date >= next_increase_date:
                    current_fee *= (1 + (annual_increase_percentage / 100))
                    payment_amount = current_fee / (12 / interval_months)
                    next_increase_date = current_date + relativedelta(months=period_months)

                # If the current date is not the 1st of the month, adjust to the 1st of next month
                if current_date.day != 1:
                    current_date = (current_date + relativedelta(months=1)).replace(day=1)

                AssociationFeeForecastPeriod.objects.create(
                    forecast=self,
                    period_date=current_date,
                    projected_fee=payment_amount
                )

                # Move to next period
                current_date = current_date + relativedelta(months=interval_months)

        except Exception as e:
            raise e

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            print(f"Generating financial forecast for {self.name}")
            FinancialForecast.objects.filter(
                source_type='association_fee_forecast',
                source_id=self.id,
                is_forecast=True
            ).delete()

            accounts = Account.validate_required_accounts(
                self.property.owner.id,
                [AccountRole.CASH, AccountRole.ASSOCIATION_FEES]
            )

            for period in self.forecast_periods.all():
                print(f"Generating financial forecast for {period.period_date}........")
                if period.projected_fee > 0:
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Forecasted association fee - {self.name}",
                        debit_amount=period.projected_fee,
                        credit_amount=0,
                        account=accounts[AccountRole.ASSOCIATION_FEES],
                        property=self.property,
                        source_type='association_fee_forecast',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )
                    print(f"Generating financial forecast for {period.period_date}........")
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Forecasted association fee - {self.name}",
                        debit_amount=0,
                        credit_amount=period.projected_fee,
                        account=accounts[AccountRole.CASH],
                        property=self.property,
                        source_type='association_fee_forecast',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

        except Exception as e:
            raise e

class AssociationFeeForecastPeriod(models.Model):
    forecast = models.ForeignKey(AssociationFeeForecast, on_delete=models.CASCADE, related_name='forecast_periods')
    period_date = models.DateField()
    projected_fee = models.FloatField(default=0.0)

    class Meta:
        ordering = ['period_date']