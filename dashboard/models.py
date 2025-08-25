from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from decimal import Decimal
import uuid
from datetime import datetime, date
from auth_app.models import AllUser as User


class DashboardMetric(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dashboard_metrics')
    metric_name = models.CharField(max_length=100)
    metric_value = models.DecimalField(max_digits=12, decimal_places=2)
    metric_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.metric_name} - {self.metric_date}"

class DashboardWidget(models.Model):
    WIDGET_TYPES = (
        ('cash_flow', 'Cash Flow'),
        ('occupancy', 'Occupancy Rate'),
        ('expenses', 'Expenses Breakdown'),
        ('income', 'Income Breakdown'),
        ('property_performance', 'Property Performance')
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dashboard_widgets')
    widget_type = models.CharField(max_length=50, choices=WIDGET_TYPES)
    position = models.IntegerField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_widget_type_display()} - {self.user}"

class DashboardFilter(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dashboard_filters')
    filter_name = models.CharField(max_length=100)
    filter_value = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.filter_name} - {self.user}"