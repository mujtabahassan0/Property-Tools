from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.apps import apps
from enum import Enum
from decimal import Decimal
from datetime import timedelta
from auth_app.models import AllUser as User
from property.models import Property
from finance.models import Account
from insurance.models import Insurance
from association.models import AssociationFee
from services.models import Service
import logging

logger = logging.getLogger(__name__)

def get_property_tax_model():
    return apps.get_model('property_taxes', 'PropertyTax')

def get_lease_model():
    return apps.get_model('lease', 'Lease')

class Forecast(models.Model):
   
    FORECAST_TYPES = [
        ('lease', 'Lease'),
        ('insurance', 'Insurance'),
        ('property_tax', 'Property Tax'),
        ('association_fee', 'Association Fee'),
        ('service', 'Service'),
    ]

    is_default = models.BooleanField(default=False, null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True)
    forecast_type = models.CharField(max_length=20, choices=FORECAST_TYPES, default='lease')
    selected_leases = models.ManyToManyField('lease.Lease', blank=True, related_name='forecast_templates')
    selected_insurance = models.ManyToManyField(Insurance, blank=True, related_name='forecast_templates')
    selected_property_taxes = models.ManyToManyField('property_taxes.PropertyTax', blank=True, related_name='forecast_templates')
    selected_association_fees = models.ManyToManyField(AssociationFee, blank=True, related_name='forecast_templates')
    selected_services = models.ManyToManyField(Service, blank=True, related_name='forecast_templates')

    annual_rent_increase = models.FloatField(null=True, blank=True)
    renewal_probability = models.FloatField(null=True, blank=True)
    expected_vacancy_months = models.IntegerField(null=True, blank=True)
    expected_tenant_improvements = models.FloatField(null=True, blank=True)
    expected_leasing_commission = models.FloatField(null=True, blank=True)
    management_fee_percentage = models.FloatField(null=True, blank=True)
    repairs_budget_percentage = models.FloatField(null=True, blank=True)

    annual_premium_increase = models.FloatField(null=True, blank=True)

    annual_tax_increase = models.FloatField(null=True, blank=True)

    annual_fee_increase = models.FloatField(null=True, blank=True)

    annual_service_increase = models.FloatField(null=True, blank=True)

    def __str__(self):
        return self.name

    def get_forecast_types(self):
        types = []
        if self.selected_leases.exists():
            types.append('lease')
        if self.selected_insurance.exists():
            types.append('insurance')
        if self.selected_property_taxes.exists():
            types.append('property_tax')
        if self.selected_association_fees.exists():
            types.append('association_fee')
        if self.selected_services.exists():
            types.append('service')
        return types

class FinancialForecast(models.Model):
    date = models.DateField()
    description = models.CharField(max_length=256)
    debit_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    credit_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    account = models.ForeignKey(Account, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE)
    source_type = models.CharField(max_length=50)
    source_id = models.IntegerField()
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    is_forecast = models.BooleanField(default=False)
    forecast = models.ForeignKey(Forecast, on_delete=models.CASCADE, null=True, blank=True, related_name='financial_forecasts')

    class Meta:
        indexes = [
            models.Index(fields=['date']),
            models.Index(fields=['source_type', 'source_id']),
            models.Index(fields=['is_forecast']),
            models.Index(fields=['forecast']),
        ]

class DefaultForecast(models.Model):
    # Lease Assumptions
    annual_rent_increase = models.FloatField(default=3.0)
    renewal_probability = models.FloatField(default=70.0)
    expected_vacancy_months = models.FloatField(default=1.5)
    expected_tenant_improvements = models.FloatField(default=1500.0)
    expected_leasing_commission = models.FloatField(default=8.0)
    management_fee_percentage = models.FloatField(default=10.0)
    repairs_budget_percentage = models.FloatField(default=5.0)

    # Other Expenses
    annual_premium_increase = models.FloatField(default=5.0)
    annual_tax_increase = models.FloatField(default=3.0)
    annual_fee_increase = models.FloatField(default=3.0)
    annual_service_increase = models.FloatField(default=3.0)

    def __str__(self):
        return "Default Forecast Settings"