from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from auth_app.models import AllUser
from property.models import Property
from finance.models import Account, AccountRole
from filesystem.models import FileSystem
from events.models import EventGeneratorMixin, Event
from dateutil.relativedelta import relativedelta
from django.db.models.signals import pre_save
from django.dispatch import receiver
from datetime import timedelta
import os
import logging

logger = logging.getLogger(__name__)

class Lease(EventGeneratorMixin, models.Model):
    LEASE_TYPES = [
        ('residential', 'Residential'),
        ('commercial', 'Commercial'),
        ('industrial', 'Industrial')
    ]

    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annually', 'Semi-Annually'),
        ('annually', 'Annually')
    ]

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('upcoming', 'Upcoming'),
        ('expired', 'Expired'),
        ('terminated', 'Terminated'),
        ('deadline soon', 'Deadline Soon'),
        ('replaced', 'Replaced')
    ]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='leases')
    lease_type = models.CharField(max_length=20, choices=LEASE_TYPES)
    tenant_name = models.CharField(max_length=128)
    tenant_email = models.EmailField(max_length=128, blank=True)
    tenant_phone = models.CharField(max_length=20, blank=True)

    start_date = models.DateField()
    end_date = models.DateField()
    monthly_rent = models.FloatField(validators=[MinValueValidator(0.01)])
    security_deposit = models.FloatField(default=0.0)
    management_fee_percentage = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    repairs_budget_percentage = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES, default='monthly')

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='upcoming')
    is_active = models.BooleanField(default=True)
    auto_renew = models.BooleanField(default=False)
    renewal_term_months = models.IntegerField(default=12)

    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    document_files = models.ManyToManyField(
        FileSystem,
        related_name='leases',
        limit_choices_to={'object_type': 'lease'},
        blank=True
    )

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.end_date <= self.start_date:
            raise ValidationError("End date must be after start date")
        if self.management_fee_percentage is not None:
            if self.management_fee_percentage < 0 or self.management_fee_percentage > 100:
                raise ValidationError("Management fee percentage must be between 0 and 100")

    def delete(self, *args, **kwargs):
        try:
            from filesystem.models import FileSystem
            lease_files = FileSystem.objects.filter(
                object_type='lease',
                object_id=self.id
            )

            LeaseScanResult.objects.filter(
                file_id__in=lease_files.values_list('id', flat=True)
            ).delete()

            for file in lease_files:
                try:
                    file.delete()
                except Exception as e:
                    logger.error(f"Error deleting file {file.file_name}: {str(e)}")

            from finance.models import FinancialForecast
            FinancialForecast.objects.filter(
                source_type='lease',
                source_id=self.id
            ).delete()

            # --- NEW: Delete all related LeaseForecast and LeaseForecastPeriod records ---
            from lease.models import LeaseForecast, LeaseForecastPeriod
            lease_forecasts = LeaseForecast.objects.filter(original_lease=self)
            for lf in lease_forecasts:
                LeaseForecastPeriod.objects.filter(forecast=lf).delete()
                FinancialForecast.objects.filter(source_type='lease', source_id=lf.id).delete()
            lease_forecasts.delete()

            super().delete(*args, **kwargs)
        except Exception as e:
            logger.error(f"Error in Lease.delete(): {str(e)}")
            raise e

    def check_status(self):
        today = timezone.now().date()

        if today < self.start_date:
            new_status = 'upcoming'
        elif today > self.end_date:
            new_status = 'expired'
        else:
            new_status = 'active'

        if new_status != self.status:
            self.status = new_status
        
        return self.status

    def generate_financial_forecast(self, repairs_budget_percentage=None):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            FinancialForecast.objects.filter(
                source_type='lease',
                source_id=self.id
            ).delete()

            required_roles = [AccountRole.CASH, AccountRole.RENTAL_INCOME]
            if self.management_fee_percentage:
                required_roles.append(AccountRole.PROPERTY_MANAGEMENT)
            if repairs_budget_percentage:
                required_roles.append(AccountRole.REPAIRS_MAINTENANCE)

            accounts = Account.validate_required_accounts(
                self.property.user.id,
                required_roles
            )

            current_date = self.start_date
            while current_date <= self.end_date:
                FinancialForecast.objects.create(
                    date=current_date,
                    description=f"Rent for {current_date.strftime('%B %Y')} - {self.tenant_name}",
                    debit_amount=self.monthly_rent,
                    credit_amount=0,
                    account=accounts[AccountRole.CASH],
                    property=self.property,
                    source_type='lease',
                    source_id=self.id,
                    is_forecast=False
                )

                FinancialForecast.objects.create(
                    date=current_date,
                    description=f"Rent for {current_date.strftime('%B %Y')} - {self.tenant_name}",
                    debit_amount=0,
                    credit_amount=self.monthly_rent,
                    account=accounts[AccountRole.RENTAL_INCOME],
                    property=self.property,
                    source_type='lease',
                    source_id=self.id,
                    is_forecast=False
                )

                if self.management_fee_percentage:
                    fee_amount = self.monthly_rent * (self.management_fee_percentage / 100)
                    FinancialForecast.objects.create(
                        date=current_date,
                        description=f"Property management fee - {current_date.strftime('%B %Y')}",
                        debit_amount=fee_amount,
                        credit_amount=0,
                        account=accounts[AccountRole.PROPERTY_MANAGEMENT],
                        property=self.property,
                        source_type='lease',
                        source_id=self.id,
                        is_forecast=False
                    )

                    FinancialForecast.objects.create(
                        date=current_date,
                        description=f"Property management fee - {current_date.strftime('%B %Y')}",
                        debit_amount=0,
                        credit_amount=fee_amount,
                        account=accounts[AccountRole.CASH],
                        property=self.property,
                        source_type='lease',
                        source_id=self.id,
                        is_forecast=False
                    )

                current_date = (current_date.replace(day=1) + relativedelta(months=1))

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

    def generate_events(self):
        """Generate events for lease deadlines"""
        if not self.end_date:
            logger.warning(f"Lease {self.id} has no end_date, cannot generate events")
            return

        # Create single lease expiry event
        try:
            Event.objects.create(
                title=f'Lease Expiry - {self.tenant_name}',
                description=f'Lease expires for {self.property.address1}',
                event_date=self.end_date,
                event_type='lease_expiry',
                related_property=self.property,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=self.property.user,
            )
            logger.info(f"Created event: Lease Expiry for {self.end_date}")
        except Exception as e:
            logger.error(f"Error creating event for Lease {self.id}: {e}")

@receiver(pre_save, sender=Lease)
def update_lease_status(sender, instance, **kwargs):
    instance.check_status()

class LeaseScanResult(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, null=True)

    tenant_name = models.CharField(max_length=128, null=True)
    monthly_rent = models.FloatField(null=True)
    security_deposit = models.FloatField(null=True)
    start_date = models.DateField(null=True)
    end_date = models.DateField(null=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Lease Scan - {self.tenant_name or 'Unnamed'}"

class LeaseForecast(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='lease_forecasts')
    original_lease = models.ForeignKey(Lease, on_delete=models.SET_NULL, null=True, related_name='forecasts')
    base_forecast = models.ForeignKey('forecast.Forecast', on_delete=models.CASCADE, related_name='lease_forecasts')
    name = models.CharField(max_length=255)
    tenant_name = models.CharField(max_length=128)
    start_date = models.DateField()
    end_date = models.DateField()
    base_monthly_rent = models.FloatField(validators=[MinValueValidator(0.01)])
    base_security_deposit = models.FloatField(default=0.0)
    payment_frequency = models.CharField(max_length=20, choices=Lease.PAYMENT_FREQUENCIES, default='monthly')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def generate_forecast_periods(self):
        try:
            self.forecast_periods.all().delete()

            # Get the original lease to determine the period length
            original_lease = self.original_lease
            if not original_lease:
                raise ValueError("Original lease is required to generate forecast periods")

            # Calculate period length in months based on original lease's start and end dates
            if original_lease.start_date and original_lease.end_date:
                # Calculate months between dates, treating partial months as full months
                period_months = (original_lease.end_date.year - original_lease.start_date.year) * 12 + \
                              (original_lease.end_date.month - original_lease.start_date.month)
                # If end date is in a different month than start date, add 1 to include both months
                if original_lease.end_date.month != original_lease.start_date.month:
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
            annual_increase_percentage = self.base_forecast.annual_rent_increase or 0
            expected_vacancy_months = self.base_forecast.expected_vacancy_months or 0

            # Determine forecast start date - always first of next month
            # This handles all month lengths (28/29/30/31) correctly
            forecast_start = original_lease.end_date + relativedelta(months=1, day=1)
            
            current_date = forecast_start
            end_date = self.end_date
            current_rent = self.base_monthly_rent

            # Track when the next lease period starts (after vacancy)
            next_lease_start = current_date
            
            while current_date <= end_date:
                if current_date == next_lease_start:
                    # Create vacancy periods
                    for i in range(expected_vacancy_months):
                        vacancy_date = current_date + relativedelta(months=i)
                        if vacancy_date <= end_date:
                            LeaseForecastPeriod.objects.create(
                                forecast=self,
                                period_date=vacancy_date,
                                projected_rent=0,
                                is_vacancy=True
                            )
                    
                    # Apply rent increase after vacancy
                    current_rent *= (1 + (annual_increase_percentage / 100))
                    
                    # Move current date to after vacancy
                    current_date = current_date + relativedelta(months=expected_vacancy_months)
                    # Set next lease period start
                    next_lease_start = current_date + relativedelta(months=period_months)
                    
                    if current_date > end_date:
                        break
                
                # Create regular rent period
                if current_date <= end_date:
                    LeaseForecastPeriod.objects.create(
                        forecast=self,
                        period_date=current_date,
                        projected_rent=current_rent,
                        is_vacancy=False
                    )
                
                # Move to next month
                current_date = current_date + relativedelta(months=1)

        except Exception as e:
            logger.error(f"Error generating forecast periods: {str(e)}")
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            # Clear existing forecasts
            FinancialForecast.objects.filter(
                source_type='lease',
                source_id=self.id
            ).delete()

            # Get required accounts
            required_roles = [AccountRole.CASH, AccountRole.RENTAL_INCOME]
            if self.base_forecast.management_fee_percentage:
                required_roles.append(AccountRole.PROPERTY_MANAGEMENT)
            if self.base_forecast.repairs_budget_percentage:
                required_roles.append(AccountRole.REPAIRS_MAINTENANCE)

            accounts = Account.validate_required_accounts(
                self.property.owner.id,
                required_roles
            )

            # Create forecasts for each period
            for period in self.forecast_periods.all():
                if period.projected_rent > 0:
                    # Create rental income entries
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Rent payment - {self.tenant_name}",
                        debit_amount=0,
                        credit_amount=period.projected_rent,
                        account=accounts[AccountRole.RENTAL_INCOME],
                        property=self.property,
                        source_type='lease',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Rent payment - {self.tenant_name}",
                        debit_amount=period.projected_rent,
                        credit_amount=0,
                        account=accounts[AccountRole.CASH],
                        property=self.property,
                        source_type='lease',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

                    # Create property management fee entries if applicable
                    if self.base_forecast.management_fee_percentage:
                        mgmt_fee = period.projected_rent * (self.base_forecast.management_fee_percentage / 100)
                        FinancialForecast.objects.create(
                            date=period.period_date,
                            description=f"Property management fee - {self.tenant_name}",
                            debit_amount=mgmt_fee,
                            credit_amount=0,
                            account=accounts[AccountRole.PROPERTY_MANAGEMENT],
                            property=self.property,
                            source_type='lease',
                            source_id=self.id,
                            is_forecast=True,
                            forecast_id=self.base_forecast
                        )

                    # Create repairs and maintenance entries if applicable
                    if self.base_forecast.repairs_budget_percentage:
                        repairs_amt = period.projected_rent * (self.base_forecast.repairs_budget_percentage / 100)
                        FinancialForecast.objects.create(
                            date=period.period_date,
                            description=f"Repairs and maintenance - {self.tenant_name}",
                            debit_amount=repairs_amt,
                            credit_amount=0,
                            account=accounts[AccountRole.REPAIRS_MAINTENANCE],
                            property=self.property,
                            source_type='lease',
                            source_id=self.id,
                            is_forecast=True,
                            forecast_id=self.base_forecast
                        )

        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

class LeaseForecastPeriod(models.Model):
    forecast = models.ForeignKey(LeaseForecast, on_delete=models.CASCADE, related_name='forecast_periods')
    period_date = models.DateField()
    projected_rent = models.FloatField(default=0.0)
    is_vacancy = models.BooleanField(default=False)

    class Meta:
        ordering = ['period_date']

class DefaultLease(models.Model):
    management_fee_percentage = models.FloatField(
        default=10.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    leasing_commission_percentage = models.FloatField(
        default=6.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    tenant_improvement = models.FloatField(
        default=5000.0,
        validators=[MinValueValidator(0)]
    )
    renewal_probability_percentage = models.FloatField(
        default=70.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    vacancy_months = models.IntegerField(
        default=3,
        validators=[MinValueValidator(0)]
    )
    monthly_repairs_percentage = models.FloatField(
        default=5.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Default Lease Setting'
        verbose_name_plural = 'Default Lease Settings'
