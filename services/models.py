from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from auth_app.models import AllUser
from property.models import Property
from finance.models import Account
from filesystem.models import FileSystem
from events.models import EventGeneratorMixin, Event
import os
import logging
from dateutil.relativedelta import relativedelta
from django.db.models import Q
from datetime import timedelta

logger = logging.getLogger(__name__)

class ServiceCategory(models.Model):
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='service_categories')
    name = models.CharField(max_length=50)
    description = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Service Categories"
        unique_together = ['user', 'name']

    def __str__(self):
        return self.name

class Service(EventGeneratorMixin, models.Model):
    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('annually', 'Annually'),
        ('one_time', 'One Time')
    ]

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('terminated', 'Terminated'),
        ('upcoming', 'Upcoming'),
        ('deadline soon', 'Deadline Soon'),
        ('replaced', 'Replaced')
    ]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='services')
    category = models.ForeignKey(ServiceCategory, on_delete=models.CASCADE, related_name='services',blank=True, null=True)
    provider_name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES)
    amount = models.FloatField(validators=[MinValueValidator(0.01)])
    auto_renew = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    document_files = models.ManyToManyField(FileSystem, blank=True, related_name='service_document_files')

    # @property
    # def documents(self):
    #     return self.document_files.all()

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.end_date and self.end_date <= self.start_date:
            raise ValidationError("End date must be after start date")

    def delete(self, *args, **kwargs):
        try:
            from filesystem.models import FileSystem
            from finance.models import FinancialForecast
            from services.models import ServiceForecast, ServiceForecastPeriod

            # Delete all scan results and files
            ServiceScanResult.objects.filter(
                file_id__in=FileSystem.objects.filter(
                    object_type='service',
                    object_id=self.id
                ).values_list('id', flat=True)
            ).delete()

            for file in self.document_files.all():
                other_files = FileSystem.objects.filter(
                    file_path=file.file_path,
                    object_type='service'
                ).exclude(id=file.id).count()

                if other_files == 0 and file.file_path and os.path.exists(file.file_path):
                    try:
                        os.remove(file.file_path)
                    except Exception as e:
                        print(f"Error deleting file {file.file_path}: {str(e)}")

                file.delete()

            # Find all related ServiceForecasts for this property that are linked to this service or are orphans
            related_forecasts = ServiceForecast.objects.filter(
                property=self.property
            ).filter(
                Q(original_service=self) | Q(original_service__isnull=True)
            )

            # Delete all forecast periods for these forecasts
            ServiceForecastPeriod.objects.filter(forecast__in=related_forecasts).delete()

            # Delete all financial forecasts for this service and its related forecasts
            FinancialForecast.objects.filter(
                Q(source_type='service', source_id=self.id) |
                Q(source_type='service_forecast', source_id__in=related_forecasts.values_list('id', flat=True))
            ).delete()

            # Delete the forecasts themselves
            related_forecasts.delete()

            # DEFENSIVE: Delete any remaining FinancialForecast for this property, for 'Service Expense'
            FinancialForecast.objects.filter(
                property=self.property,
                account__name='Service Expense'
            ).delete()

            super().delete(*args, **kwargs)
        except Exception as e:
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            FinancialForecast.objects.filter(
                source_type='service',
                source_id=self.id
            ).delete()

            required_roles = [AccountRole.CASH, AccountRole.SERVICE_EXPENSE]
            accounts = Account.validate_required_accounts(
                self.property.owner.id,
                required_roles
            )

            payment_dates = []
            if self.payment_frequency == 'one_time':
                payment_dates = [self.start_date]
            else:
                current_date = self.start_date.replace(day=1)
                end_month = self.end_date.replace(day=1)
                while current_date <= end_month:
                    payment_dates.append(current_date)
                    if self.payment_frequency == 'monthly':
                        current_date += relativedelta(months=1)
                    elif self.payment_frequency == 'quarterly':
                        current_date += relativedelta(months=3)
                    elif self.payment_frequency == 'annually':
                        current_date += relativedelta(years=1)
                    else:
                        break

            for payment_date in payment_dates:
                FinancialForecast.objects.create(
                    date=payment_date,
                    description=f"Service payment to {self.provider_name} - {self.category.name}",
                    debit_amount=self.amount,
                    credit_amount=0,
                    account=accounts[AccountRole.SERVICE_EXPENSE],
                    property=self.property,
                    source_type='service',
                    source_id=self.id,
                    is_forecast=False
                )

                FinancialForecast.objects.create(
                    date=payment_date,
                    description=f"Service payment to {self.provider_name} - {self.category.name}",
                    debit_amount=0,
                    credit_amount=self.amount,
                    account=accounts[AccountRole.CASH],
                    property=self.property,
                    source_type='service',
                    source_id=self.id,
                    is_forecast=False
                )

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

    def generate_events(self):
        """Generate events for service contract deadlines"""
        if not self.end_date:
            logger.warning(f"Service {self.id} has no end_date, cannot generate events")
            return

        # Create single service contract expiry event
        try:
            Event.objects.create(
                title=f'Service Contract Expiry - {self.provider_name}',
                description=f'Service contract expires for {self.property.address1} ({self.category.name if self.category else "Service"})',
                event_date=self.end_date,
                event_type='service_expiry',
                related_property=self.property,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=self.property.user,
            )
            logger.info(f"Created event: Service Contract Expiry for {self.end_date}")
        except Exception as e:
            logger.error(f"Error creating event for Service {self.id}: {e}")

class ServicePayment(models.Model):
    STATUS_CHOICES = [
        ('upcoming', 'Upcoming'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue')
    ]

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='payments')
    due_date = models.DateField()
    amount = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_date = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=50, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class ServiceScanResult(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected')
    ]

    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annually', 'Semi-Annually'),
        ('annually', 'Annually'),
        ('one_time', 'One Time')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, null=True)
    service_category = models.ForeignKey(ServiceCategory, on_delete=models.SET_NULL, null=True)
    provider = models.CharField(max_length=128, null=True)
    payment_amount = models.FloatField(null=True)
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES, null=True, blank=True)
    start_date = models.DateField(null=True)
    end_date = models.DateField(null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

class ServiceForecast(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='service_forecasts')
    original_service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, related_name='forecasts')
    category = models.ForeignKey(ServiceCategory, on_delete=models.PROTECT)
    name = models.CharField(max_length=128)
    start_date = models.DateField()
    end_date = models.DateField()
    base_annual_amount = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_frequency = models.CharField(max_length=20, choices=Service.PAYMENT_FREQUENCIES)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    base_forecast = models.ForeignKey('forecast.Forecast', on_delete=models.CASCADE, related_name='service_forecasts', null=True, blank=True)

    def generate_forecast_periods(self, annual_increase_percentage=0):
        try:
            self.forecast_periods.all().delete()

            original_service = self.original_service
            if not original_service:
                raise ValueError("Original service is required to generate forecast periods")

            # Calculate the period length in months
            period_months = (original_service.end_date.year - original_service.start_date.year) * 12 + \
                            (original_service.end_date.month - original_service.start_date.month) + 1

            if self.payment_frequency == 'one_time':
                ServiceForecastPeriod.objects.create(
                    forecast=self,
                    period_date=self.start_date,
                    projected_amount=self.base_annual_amount * (1 + (annual_increase_percentage / 100))
                )
                return

            current_date = self.start_date
            end_date = self.end_date

            # Apply the first increase immediately
            current_amount = self.base_annual_amount * (1 + (annual_increase_percentage / 100))
            months_since_increase = 0

            while current_date <= end_date:
                ServiceForecastPeriod.objects.create(
                    forecast=self,
                    period_date=current_date,
                    projected_amount=current_amount
                )

                current_date = current_date + relativedelta(months=1)
                months_since_increase += 1

                # Apply increase every period_months
                if months_since_increase == period_months:
                    current_amount *= (1 + (annual_increase_percentage / 100))
                    months_since_increase = 0

        except Exception as e:
            logger.error(f"Error generating service forecast periods: {str(e)}")
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            # Clear existing forecasts
            FinancialForecast.objects.filter(
                source_type='service',
                source_id=self.id
            ).delete()

            # Get required accounts
            required_roles = [AccountRole.CASH, AccountRole.SERVICE_EXPENSE]
            accounts = Account.validate_required_accounts(
                self.property.owner.id,
                required_roles
            )

            # Create forecasts for each period
            for period in self.forecast_periods.all():
                if period.projected_amount > 0:
                    # Create the expense entry
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Service payment - {self.name} ({self.category.name})",
                        debit_amount=period.projected_amount,
                        credit_amount=0,
                        account=accounts[AccountRole.SERVICE_EXPENSE],
                        property=self.property,
                        source_type='service',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

                    # Create the cash entry
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Service payment - {self.name} ({self.category.name})",
                        debit_amount=0,
                        credit_amount=period.projected_amount,
                        account=accounts[AccountRole.CASH],
                        property=self.property,
                        source_type='service',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                        
                    )

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

class ServiceForecastPeriod(models.Model):
    forecast = models.ForeignKey(ServiceForecast, on_delete=models.CASCADE, related_name='forecast_periods')
    period_date = models.DateField()
    projected_amount = models.FloatField(default=0.0)

    class Meta:
        ordering = ['period_date']