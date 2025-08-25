from rest_framework import serializers
from .models import DashboardMetric, DashboardWidget, DashboardFilter

class DashboardMetricSerializer(serializers.ModelSerializer):
    class Meta:
        model = DashboardMetric
        fields = ['id', 'user', 'metric_name', 'metric_value', 'metric_date', 'created_at']
        read_only_fields = ['id', 'created_at']

class DashboardWidgetSerializer(serializers.ModelSerializer):
    class Meta:
        model = DashboardWidget
        fields = ['id', 'user', 'widget_type', 'position', 'is_active', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

class DashboardFilterSerializer(serializers.ModelSerializer):
    class Meta:
        model = DashboardFilter
        fields = ['id', 'user', 'filter_name', 'filter_value', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']
