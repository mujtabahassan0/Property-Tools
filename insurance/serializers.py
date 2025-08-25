from rest_framework import serializers
from .models import Insurance, InsuranceScanResult, InsuranceForecast, InsuranceForecastPeriod
from property.models import Property
from datetime import datetime, timedelta
from filesystem.models import FileSystem
from django.conf import settings
from django.core.files.storage import default_storage

class InsuranceFileSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_path', 'file_type', 'file_size', 'document_subtype', 'created_at', 'file_url']

    def get_file_url(self, obj):
        if obj.file_path:
            try:
                return default_storage.url(obj.file_path.name)
            except Exception:
                return None
        return None

class PropertyChoiceField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        user = self.context['request'].user
        return Property.objects.filter(user=user)

    def to_representation(self, value):
        if isinstance(value, Property):
            property_instance = value
        else:
            property_instance = Property.objects.get(id=value.pk)
            
        return {
            'id': property_instance.id,
            'address': f"{property_instance.address1}, {property_instance.city}"
        }

class InsuranceForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = InsuranceForecastPeriod
        fields = ['id', 'period_date', 'projected_premium']
        read_only_fields = ['id']

class InsuranceForecastSerializer(serializers.ModelSerializer):
    property = PropertyChoiceField()
    forecast_periods = InsuranceForecastPeriodSerializer(many=True, read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = InsuranceForecast
        fields = [
            'id', 'property', 'original_insurance', 'name',
            'start_date', 'end_date', 'base_annual_premium',
            'payment_frequency', 'annual_increase_percentage', 'is_active', 
            'forecast_periods', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']

    def validate(self, data):
        if data['end_date'] <= data['start_date']:
            raise serializers.ValidationError("End date must be after start date")
        return data

class InsuranceSerializer(serializers.ModelSerializer):
    property = PropertyChoiceField()
    status = serializers.SerializerMethodField()
    days_until_renewal = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
    document_files = serializers.SerializerMethodField()
    forecasts = serializers.SerializerMethodField()

    class Meta:
        model = Insurance
        fields = [
            'id', 'property', 'policy_start_date', 
            'policy_end_date', 'premium', 'payment_frequency',
            'status', 'days_until_renewal', 'created_at', 'updated_at',
            'document_files', 'forecasts',
        ]

    def get_status(self, obj):
        today = datetime.now().date()
        ten_days = today + timedelta(days=10)

        # Check if there's an active insurance for the same property
        active_insurance = Insurance.objects.filter(
            property=obj.property,
            policy_start_date__lte=today,
            policy_end_date__gt=today
        ).exclude(id=obj.id).first()

        # If expired, check if there's an active insurance
        if obj.policy_end_date < today:
            if active_insurance:
                return "replaced"
            return "expired"
        elif obj.policy_end_date <= ten_days:
            return "deadline soon"
        elif obj.policy_start_date > today:
            return "upcoming"
        else:
            return "active"

    def get_days_until_renewal(self, obj):
        today = datetime.now().date()
        return (obj.policy_end_date - today).days

    def get_document_files(self, obj):
        return InsuranceFileSerializer(obj.document_files.all(), many=True, context=self.context).data

    def get_forecasts(self, obj):
        forecasts = InsuranceForecast.objects.filter(
            original_insurance=obj
        ).order_by('-created_at')
        return InsuranceForecastSerializer(forecasts, many=True).data

class InsuranceCreateUpdateSerializer(serializers.ModelSerializer):
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property'
    )

    class Meta:
        model = Insurance
        fields = [
            'property_id', 'policy_start_date', 
            'policy_end_date', 'premium', 'payment_frequency'
        ]

    def validate_property_id(self, value):
        if value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value

    def validate(self, data):
        if data['policy_end_date'] <= data['policy_start_date']:
            raise serializers.ValidationError("Policy end date must be after start date")
        return data

class InsuranceScanResultSerializer(serializers.ModelSerializer):
    file_details = InsuranceFileSerializer(source='file', read_only=True)
    property_address = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = InsuranceScanResult
        fields = [
            'id', 'property_id', 'property_address', 'premium', 
            'start_date', 'end_date', 'provider', 'status',
            'file_id', 'file_details', 'created_at'
        ]

    def get_property_address(self, obj):
        if obj.property:
            return f"{obj.property.address1}, {obj.property.city}"
        return None

class InsuranceForecastCreateSerializer(serializers.ModelSerializer):
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        required=False
    )
    annual_increase_percentage = serializers.FloatField(required=False, default=0)

    class Meta:
        model = InsuranceForecast
        fields = [
            'property_id', 'name', 'start_date', 'end_date',
            'base_annual_premium', 'payment_frequency',
            'annual_increase_percentage'
        ]

    def validate_property_id(self, value):
        if value and value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value

    def create(self, validated_data):
        annual_increase = validated_data.pop('annual_increase_percentage', 0)
        forecast = super().create(validated_data)
        forecast.annual_increase_percentage = annual_increase
        forecast.save()
        forecast.generate_forecast_periods(annual_increase)
        return forecast 