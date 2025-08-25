from rest_framework import serializers
from django.utils import timezone
from .models import (
    AssetCategory,
    Asset,
    Warranty,
    ServiceRecord,
    MaintenanceSchedule,
    Alert
)
from property.serializers import PropertySerializer


class AssetCategorySerializer(serializers.ModelSerializer):
    """Serializer for asset categories with hierarchical support."""
    subcategories = serializers.SerializerMethodField()
    full_path = serializers.ReadOnlyField()
    depth_level = serializers.ReadOnlyField()
    asset_count = serializers.SerializerMethodField()

    class Meta:
        model = AssetCategory
        fields = [
            'id', 'name', 'parent_category', 'expected_lifespan_years',
            'maintenance_frequency_months', 'description', 'subcategories',
            'full_path', 'depth_level', 'asset_count', 'created_at', 'updated_at'
        ]

    def get_subcategories(self, obj):
        """Get subcategories for hierarchical display."""
        subcategories = obj.subcategories.all()
        return AssetCategorySerializer(subcategories, many=True, context=self.context).data

    def get_asset_count(self, obj):
        """Get count of assets in this category."""
        return obj.assets.count()


class WarrantySerializer(serializers.ModelSerializer):
    """Serializer for warranties."""
    asset_name = serializers.CharField(source='asset.name', read_only=True)
    is_active = serializers.ReadOnlyField()
    days_until_expiry = serializers.ReadOnlyField()
    expiry_status = serializers.ReadOnlyField()

    class Meta:
        model = Warranty
        fields = [
            'id', 'asset', 'vendor_name', 'warranty_type', 'start_date', 'end_date',
            'coverage_description', 'claim_phone', 'claim_email', 'claim_website',
            'is_transferable', 'asset_name', 'is_active',
            'days_until_expiry', 'expiry_status', 'created_at'
        ]

    def validate(self, data):
        """Validate warranty dates."""
        if data.get('end_date') and data.get('start_date'):
            if data['end_date'] <= data['start_date']:
                raise serializers.ValidationError("End date must be after start date.")
        return data


class ServiceRecordSerializer(serializers.ModelSerializer):
    """Serializer for service records."""
    asset_name = serializers.CharField(source='asset.name', read_only=True)
    condition_improvement = serializers.ReadOnlyField()

    class Meta:
        model = ServiceRecord
        fields = [
            'id', 'asset', 'vendor_name', 'service_type', 'service_date', 'description',
            'cost', 'warranty_work', 'next_service_due', 'condition_before',
            'condition_after', 'work_performed', 'parts_replaced', 'recommendations',
            'asset_name', 'condition_improvement', 'created_at'
        ]


class MaintenanceScheduleSerializer(serializers.ModelSerializer):
    """Serializer for maintenance schedules."""
    asset_name = serializers.CharField(source='asset.name', read_only=True)
    is_overdue = serializers.ReadOnlyField()
    days_until_due = serializers.ReadOnlyField()

    class Meta:
        model = MaintenanceSchedule
        fields = [
            'id', 'asset', 'schedule_name', 'frequency_months', 'description',
            'estimated_cost', 'preferred_vendor_name', 'last_performed_date',
            'next_due_date', 'is_active', 'asset_name',
            'is_overdue', 'days_until_due', 'created_at', 'updated_at'
        ]


class AlertSerializer(serializers.ModelSerializer):
    """Serializer for alerts."""
    asset_name = serializers.CharField(source='asset.name', read_only=True)
    is_urgent = serializers.ReadOnlyField()
    priority_level = serializers.ReadOnlyField()

    class Meta:
        model = Alert
        fields = [
            'id', 'user', 'asset', 'alert_type', 'title', 'message',
            'alert_date', 'is_read', 'is_dismissed', 'asset_name',
            'is_urgent', 'priority_level', 'created_at'
        ]


class AssetSerializer(serializers.ModelSerializer):
    """Serializer for assets with related data."""
    property_data = PropertySerializer(source='property_obj', read_only=True)
    category_data = AssetCategorySerializer(source='category', read_only=True)
    warranties = WarrantySerializer(many=True, read_only=True)
    recent_service_records = serializers.SerializerMethodField()
    maintenance_schedules = MaintenanceScheduleSerializer(many=True, read_only=True)
    age_years = serializers.ReadOnlyField()
    replacement_status = serializers.ReadOnlyField()
    condition_status = serializers.ReadOnlyField()

    class Meta:
        model = Asset
        fields = [
            'id', 'property_obj', 'category', 'name', 'brand', 'model', 'serial_number',
            'location_description', 'install_date', 'purchase_price', 'current_value',
            'expected_replacement_date', 'condition_rating', 'notes', 'is_active',
            'property_data', 'category_data', 'warranties', 'recent_service_records',
            'maintenance_schedules', 'age_years', 'replacement_status', 'condition_status',
            'created_at', 'updated_at'
        ]

    def get_recent_service_records(self, obj):
        """Get recent service records for the asset."""
        recent_records = obj.service_records.all()[:5]  # Last 5 records
        return ServiceRecordSerializer(recent_records, many=True, context=self.context).data


class AssetListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for asset lists."""
    property_address = serializers.CharField(source='property_obj.address1', read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)
    age_years = serializers.ReadOnlyField()
    replacement_status = serializers.ReadOnlyField()
    condition_status = serializers.ReadOnlyField()
    warranty_count = serializers.SerializerMethodField()

    class Meta:
        model = Asset
        fields = [
            'id', 'name', 'brand', 'model', 'condition_rating', 'install_date',
            'expected_replacement_date', 'is_active', 'property_address',
            'category_name', 'age_years', 'replacement_status', 'condition_status',
            'warranty_count'
        ]

    def get_warranty_count(self, obj):
        """Get count of active warranties."""
        return obj.warranties.filter(end_date__gte=timezone.now().date()).count()


class AssetCreateUpdateSerializer(serializers.ModelSerializer):
    """Serializer for creating and updating assets."""
    
    class Meta:
        model = Asset
        fields = [
            'property_obj', 'category', 'name', 'brand', 'model', 'serial_number',
            'location_description', 'install_date', 'purchase_price', 'current_value',
            'expected_replacement_date', 'condition_rating', 'notes', 'is_active'
        ]

    def validate_property_obj(self, value):
        """Validate that the user owns the property."""
        request = self.context.get('request')
        if request and request.user:
            if value.user != request.user:
                raise serializers.ValidationError("You can only add assets to your own properties.")
        return value


# Dashboard and reporting serializers
class AssetSummarySerializer(serializers.Serializer):
    """Serializer for asset summary statistics."""
    total_assets = serializers.IntegerField()
    assets_by_condition = serializers.DictField()
    assets_by_category = serializers.DictField()
    upcoming_replacements = serializers.IntegerField()
    expiring_warranties = serializers.IntegerField()
    overdue_maintenance = serializers.IntegerField()
    total_asset_value = serializers.DecimalField(max_digits=12, decimal_places=2)


class WarrantyExpiryReportSerializer(serializers.Serializer):
    """Serializer for warranty expiry reports."""
    expiring_in_30_days = serializers.ListField(child=WarrantySerializer())
    expiring_in_90_days = serializers.ListField(child=WarrantySerializer())
    expired = serializers.ListField(child=WarrantySerializer())


class MaintenanceDueReportSerializer(serializers.Serializer):
    """Serializer for maintenance due reports."""
    overdue = serializers.ListField(child=MaintenanceScheduleSerializer())
    due_this_week = serializers.ListField(child=MaintenanceScheduleSerializer())
    due_this_month = serializers.ListField(child=MaintenanceScheduleSerializer())


class ReplacementForecastSerializer(serializers.Serializer):
    """Serializer for replacement forecasting."""
    next_12_months = serializers.ListField(child=AssetListSerializer())
    next_24_months = serializers.ListField(child=AssetListSerializer())
    estimated_costs = serializers.DictField() 