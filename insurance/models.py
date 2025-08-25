from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from dateutil.relativedelta import relativedelta
from auth_app.models import AllUser
from property.models import Property
from filesystem.models import FileSystem
from finance.services import FinancialForecastGenerator
from events.models import EventGeneratorMixin, Event
import os
import logging
from datetime import timedelta

logger = logging.getLogger(__name__)

class Insurance(EventGeneratorMixin, models.Model):
    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annually', 'Semi-Annually'),
        ('annually', 'Annually')
    ]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='insurances')
    policy_start_date = models.DateField()
    policy_end_date = models.DateField()
    # provider = models.CharField(max_length=128)
    premium = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    document_files = models.ManyToManyField(
        FileSystem,
        related_name='insurances',
        limit_choices_to={'object_type': 'insurance'},
        blank=True
    )

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.policy_end_date <= self.policy_start_date:
            raise ValidationError("Policy end date must be after start date")

    def delete(self, *args, **kwargs):
        try:
            from finance.models import FinancialForecast
            InsuranceScanResult.objects.filter(
                file__object_type='insurance',
                file__object_id=self.id
            ).delete()

            for file in self.document_files.all():
                if file.file_path and os.path.exists(str(file.file_path)):
                    try:
                        os.remove(str(file.file_path))
                    except Exception as e:
                        print(f"Error deleting file {file.file_path}: {str(e)}")
                file.delete()

            FileSystem.objects.filter(
                object_type='insurance',
                object_id=self.id
            ).delete()

            FinancialForecast.objects.filter(
                source_type='insurance',
                source_id=self.id
            ).delete()

            # --- NEW: Delete all related InsuranceForecast and InsuranceForecastPeriod records ---
            from insurance.models import InsuranceForecast, InsuranceForecastPeriod
            insurance_forecasts = InsuranceForecast.objects.filter(original_insurance=self)
            for inf in insurance_forecasts:
                InsuranceForecastPeriod.objects.filter(forecast=inf).delete()
                FinancialForecast.objects.filter(source_type='insurance_forecast', source_id=inf.id).delete()
            insurance_forecasts.delete()

            super().delete(*args, **kwargs)
        except Exception as e:
            raise e

    def generate_financial_forecast(self):
        try:
            from finance.models import FinancialForecast, Account, AccountRole
            # Ensure we have a Property instance for validation
            if isinstance(self.property, int):
                from property.models import Property
                property_instance = Property.objects.get(id=self.property)
                self.property = property_instance

            # Pass the insurance instance (self) to the generator
            generator = FinancialForecastGenerator(self, 'insurance')
            
            generator.clear_existing_forecasts()
            
            required_roles = [AccountRole.CASH, AccountRole.INSURANCE_EXPENSE]
    
            accounts = generator.get_required_accounts(required_roles)
            
            # self.premium represents the payment amount per payment period
            if self.payment_frequency == 'monthly':
                payment_amount = self.premium  # premium per month
                months_increment = 1
            elif self.payment_frequency == 'quarterly':
                payment_amount = self.premium  # premium per quarter (3 months)
                months_increment = 3
            elif self.payment_frequency == 'semi_annually':
                payment_amount = self.premium  # premium per 6 months
                months_increment = 6
            else:  # annually
                payment_amount = self.premium  # premium per year
                months_increment = 12

            current_date = self.policy_start_date
        
            while current_date <= self.policy_end_date:
                generator.create_double_entry(
                    date=current_date,
                    description=f"Insurance payment - {self.payment_frequency}",
                    amount=payment_amount,
                    debit_account_id=accounts[AccountRole.INSURANCE_EXPENSE].id,
                    credit_account_id=accounts[AccountRole.CASH].id
                )
            
                # Calculate next payment date
                if current_date.month + months_increment > 12:
                    new_year = current_date.year + ((current_date.month + months_increment - 1) // 12)
                    new_month = ((current_date.month + months_increment - 1) % 12) + 1
                    current_date = current_date.replace(year=new_year, month=new_month)
                else:
                    current_date = current_date.replace(month=current_date.month + months_increment)
            
            logger.info("Successfully generated all forecast entries")
            
        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}")
            raise

    def generate_events(self):
        """Generate events for insurance policy deadlines"""
        if not self.policy_end_date:
            logger.warning(f"Insurance {self.id} has no policy_end_date, cannot generate events")
            return

        # Create single insurance policy expiry event
        try:
            Event.objects.create(
                title=f'Insurance Policy Expiry - {self.property.address1}',
                description=f'Insurance policy expires for {self.property.address1}',
                event_date=self.policy_end_date,
                event_type='insurance_expiry',
                related_property=self.property,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=self.property.user,
            )
            logger.info(f"Created event: Insurance Policy Expiry for {self.policy_end_date}")
        except Exception as e:
            logger.error(f"Error creating event for Insurance {self.id}: {e}")

class InsuranceScanResult(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, null=True)
    premium = models.FloatField(null=True)
    start_date = models.DateField(null=True)
    end_date = models.DateField(null=True)
    provider = models.CharField(max_length=128, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

class InsuranceForecast(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='insurance_forecasts')
    original_insurance = models.ForeignKey(Insurance, on_delete=models.SET_NULL, null=True, related_name='forecasts')
    name = models.CharField(max_length=128)
    start_date = models.DateField()
    end_date = models.DateField()
    base_annual_premium = models.FloatField(validators=[MinValueValidator(0.01)])
    payment_frequency = models.CharField(max_length=20, choices=Insurance.PAYMENT_FREQUENCIES)
    annual_increase_percentage = models.FloatField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    base_forecast = models.ForeignKey('forecast.Forecast', on_delete=models.CASCADE, related_name='insurance_forecasts', null=True, blank=True)

    def generate_forecast_periods(self, annual_increase_percentage=None):
        try:
            self.forecast_periods.all().delete()

            # Use the passed value or fall back to the model's value
            increase_percentage = annual_increase_percentage if annual_increase_percentage is not None else self.annual_increase_percentage
            print(f"Generating forecast periods for insurance forecast {self.id} with increase {increase_percentage}%")

            # Ensure we have proper date objects
            current_date = self.start_date
            end_date = self.end_date
            current_premium = self.base_annual_premium

            # Get the original insurance to determine the period length
            original_insurance = self.original_insurance
            if not original_insurance:
                raise ValueError("Original insurance is required to generate forecast periods")

            # Calculate period length in months based on original insurance's start and end dates
            if original_insurance.policy_start_date and original_insurance.policy_end_date:
                # Calculate months between dates, treating partial months as full months
                period_months = (original_insurance.policy_end_date.year - original_insurance.policy_start_date.year) * 12 + \
                              (original_insurance.policy_end_date.month - original_insurance.policy_start_date.month)
                # If end date is in a different month than start date, add 1 to include both months
                if original_insurance.policy_end_date.month != original_insurance.policy_start_date.month:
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
            current_premium *= (1 + (increase_percentage / 100))
            payment_amount = current_premium / (12 / interval_months)

            # Track when to apply the next increase
            next_increase_date = current_date + relativedelta(months=period_months)

            while current_date <= end_date:
                # Apply increase if we've reached the next period
                if current_date >= next_increase_date:
                    current_premium *= (1 + (increase_percentage / 100))
                    payment_amount = current_premium / (12 / interval_months)
                    next_increase_date = current_date + relativedelta(months=period_months)

                # If the current date is not the 1st of the month, adjust to the 1st of next month
                if current_date.day != 1:
                    current_date = (current_date + relativedelta(months=1)).replace(day=1)

                InsuranceForecastPeriod.objects.create(
                    forecast=self,
                    period_date=current_date,
                    projected_premium=payment_amount
                )

                # Move to next period
                current_date = current_date + relativedelta(months=interval_months)

        except Exception as e:
            logger.error(f"Error generating insurance forecast periods: {str(e)}")
            raise

    def generate_financial_forecast(self):
        from finance.models import FinancialForecast, Account, AccountRole

        try:
            FinancialForecast.objects.filter(
                source_type='insurance_forecast',
                source_id=self.id,
                is_forecast=True
            ).delete()

            accounts = Account.validate_required_accounts(
                self.property.user.id,
                [AccountRole.CASH, AccountRole.INSURANCE_EXPENSE]
            )

            for period in self.forecast_periods.all():
                if period.projected_premium > 0:
                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Forecasted insurance premium - {self.name}",
                        debit_amount=period.projected_premium,
                        credit_amount=0,
                        account=accounts[AccountRole.INSURANCE_EXPENSE],
                        property=self.property,
                        source_type='insurance_forecast',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

                    FinancialForecast.objects.create(
                        date=period.period_date,
                        description=f"Forecasted insurance premium - {self.name}",
                        debit_amount=0,
                        credit_amount=period.projected_premium,
                        account=accounts[AccountRole.CASH],
                        property=self.property,
                        source_type='insurance_forecast',
                        source_id=self.id,
                        is_forecast=True,
                        forecast_id=self.base_forecast
                    )

        except Exception as e:
            logger.error(f"Error generating financial forecast for insurance {self.id}: {str(e)}")
            raise


class InsuranceForecastPeriod(models.Model):
    forecast = models.ForeignKey(InsuranceForecast, on_delete=models.CASCADE, related_name='forecast_periods')
    period_date = models.DateField()
    projected_premium = models.FloatField(default=0.0)

    class Meta:
        ordering = ['period_date']