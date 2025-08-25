from rest_framework import serializers
from .models import AssociationFee, AssociationPayment, AssociationScanResult, AssociationFeeForecast, AssociationFeeForecastPeriod
from property.serializers import PropertySerializer
from filesystem.serializers import FileSystemSerializer
from property.models import Property
from datetime import datetime, timedelta

class AssociationPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssociationPayment
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')

    def validate_association_fee(self, value):
        request = self.context.get('request')
        if not request or not request.user:
            raise serializers.ValidationError("User context is required")

        try:
            if value.property.user != request.user:
                raise serializers.ValidationError("Association fee does not belong to the current user")
            return value
        except Exception as e:
            raise serializers.ValidationError(str(e))

class AssociationScanResultSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    file = FileSystemSerializer(read_only=True)

    class Meta:
        model = AssociationScanResult
        fields = '__all__'
        read_only_fields = ('created_at',)

class AssociationFeeForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssociationFeeForecastPeriod
        fields = '__all__'

class AssociationFeeForecastSerializer(serializers.ModelSerializer):
    forecast_periods = serializers.SerializerMethodField()
    class Meta:
        model = AssociationFeeForecast
        fields = '__all__'

    def get_forecast_periods(self, obj):
        periods = AssociationFeeForecastPeriod.objects.filter(forecast=obj)
        return AssociationFeeForecastPeriodSerializer(periods, many=True).data

class AssociationFeeSerializer(serializers.ModelSerializer):
    payments = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    property = PropertySerializer(read_only=True)
    property_id = serializers.IntegerField(write_only=True)
    status = serializers.SerializerMethodField()
    document_files = FileSystemSerializer(many=True, read_only=True)
    forecasts = serializers.SerializerMethodField()
    is_active = serializers.SerializerMethodField()

    class Meta:
        model = AssociationFee
        fields = [
            'id', 'property', 'property_id', 'association', 'fee_type',
            'fee_amount', 'payment_frequency', 'is_active', 'status',
            'created_at', 'updated_at', 'payments', 'document_files', 'forecasts',
            'start_date', 'end_date'
        ]
        read_only_fields = ('created_at', 'updated_at', 'is_active', 'status')

    def get_status(self, obj):
        today = datetime.now().date()
        ten_days = today + timedelta(days=10)

        # Check if there's an active association fee for the same property
        active_fee = AssociationFee.objects.filter(
            property=obj.property,
            start_date__lte=today,
            end_date__gt=today
        ).exclude(id=obj.id).first()

        # If expired, check if there's an active insurance
        if obj.end_date is not None and obj.end_date < today:
            if active_fee:
                return "replaced"
            return "expired"
        elif obj.end_date is not None and obj.end_date <= ten_days:
            return "deadline soon"
        elif obj.start_date is not None and obj.start_date > today:
            return "upcoming"
        else:
            return "active"

    def get_is_active(self, obj):
        status = self.get_status(obj)
        return status in ["active", "deadline soon", "replaced"]

    def get_forecasts(self, obj):
        forecasts = AssociationFeeForecast.objects.filter(original_fee=obj)
        return AssociationFeeForecastSerializer(forecasts, many=True).data

    def validate_property_id(self, value):
        request = self.context.get('request')
        if not request or not request.user:
            raise serializers.ValidationError("User context is required")
        try:
            property = Property.objects.get(id=value, user=request.user)
            return property.id
        except Property.DoesNotExist:
            raise serializers.ValidationError("Property not found or does not belong to the current user")
