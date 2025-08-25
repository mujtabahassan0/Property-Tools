from rest_framework import serializers
from .models import (
    PropertyTax,
    PropertyTaxScanResult,
    PropertyTaxForecast,
    PropertyTaxForecastPeriod
)
from property.models import Property
from filesystem.models import FileSystem
from forecast.models import Forecast
from datetime import datetime, timedelta
from decimal import Decimal

class FileSystemSerializer(serializers.ModelSerializer):
    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_type', 'file_size', 'file_path', 'uploaded_at']
        read_only_fields = ['file_name', 'file_type', 'file_size', 'uploaded_at']

class PropertyTaxDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_type', 'file_size', 'file_path']
        read_only_fields = ['file_name', 'file_type', 'file_size', 'file_path']

class ForecastSerializer(serializers.ModelSerializer):
    class Meta:
        model = Forecast
        fields = [
            'id', 'user', 'name', 'description', 'created_at', 'is_active',
            'forecast_type', 'annual_tax_increase'
        ]
        read_only_fields = ['user', 'created_at', 'forecast_type']
        
    def validate(self, data):
        data['forecast_type'] = 'property_tax'
        return data

class PropertyTaxSerializer(serializers.ModelSerializer):
    documents = PropertyTaxDocumentSerializer(source='document_files', many=True, read_only=True)
    property_address = serializers.SerializerMethodField()
    tax_forecasts = serializers.SerializerMethodField()
    deleted_documents = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True
    )
    status = serializers.SerializerMethodField()

    class Meta:
        model = PropertyTax
        fields = [
            'id', 'property_id', 'property_address', 'assessment_year', 'payment_status', 'status',
            'amount', 'due_date', 'documents', 'tax_forecasts', 'deleted_documents',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at', 'property_address', 'tax_forecasts']

    def get_status(self, obj):
        today = datetime.now().date()
        ten_days = today + timedelta(days=10)

        # Check if there's an active property tax for the same property and assessment year
        active_tax = PropertyTax.objects.filter(
            property_id=obj.property_id,
            assessment_year=obj.assessment_year,
            due_date__gt=today
        ).exclude(id=obj.id).first()

        # If expired, check if there's an active tax
        if obj.due_date and obj.due_date < today:
            if active_tax:
                return "replaced"
            return "expired"
        elif obj.due_date and obj.due_date <= ten_days:
            return "deadline soon"
        elif obj.due_date and obj.due_date > today:
            return "active"
        else:
            return "pending"  # fallback status when due_date is not set

    def get_property_address(self, obj):
        if hasattr(obj.property_id, 'address1') and hasattr(obj.property_id, 'city'):
            return f"{obj.property_id.address1}, {obj.property_id.city}"
        return ""

    def get_tax_forecasts(self, obj):
        forecasts = PropertyTaxForecast.objects.filter(
            property_id=obj.property_id,
            is_active=True
        ).order_by('-created_at')
        return PropertyTaxForecastSerializer(forecasts, many=True).data

    def validate_property_id(self, value):
        user = self.context['request'].user
        if hasattr(value, 'owner'):
            if value.owner != user:
                raise serializers.ValidationError("You don't have permission to use this property.")
        elif hasattr(value, 'user'):
            if value.user != user:
                raise serializers.ValidationError("You don't have permission to use this property.")
        else:
            raise serializers.ValidationError("Unable to validate property ownership.")
        return value

    def validate_deleted_documents(self, value):
        if not value:
            return []
            
        try:
            # Remove any whitespace and brackets
            clean_str = value.strip('[]').replace(' ', '')
            if not clean_str:
                return []
                
            # Split by comma and convert to integers
            doc_ids = []
            for id_str in clean_str.split(','):
                if id_str:  # Skip empty strings
                    try:
                        doc_ids.append(int(id_str))
                    except ValueError:
                        continue  # Skip invalid integers
                        
            return doc_ids
        except (ValueError, AttributeError):
            return []  # Return empty list if any error occurs

    def update(self, instance, validated_data):
        deleted_documents = validated_data.pop('deleted_documents', [])
        
        # Handle document deletions if any are specified
        if deleted_documents:
            from filesystem.models import FileSystem
            # Get the documents that belong to this property tax record
            existing_docs = FileSystem.objects.filter(
                id__in=deleted_documents,
                propertytax=instance
            )
            
            # Delete each document
            for doc in existing_docs:
                doc.delete()  # This will trigger the file deletion from S3 as well
        
        return super().update(instance, validated_data)

class PropertyTaxScanResultSerializer(serializers.ModelSerializer):
    file_details = PropertyTaxDocumentSerializer(source='file', read_only=True)
    property_address = serializers.SerializerMethodField()

    class Meta:
        model = PropertyTaxScanResult
        fields = [
            'id', 'user', 'file', 'file_details', 'property_id', 'property_address', 'assessment_year',
            'amount', 'due_date', 'status', 'created_at'
        ]
        read_only_fields = ['created_at', 'file_details']

    def get_property_address(self, obj):
        if obj.property_id:
            return f"{obj.property_id.address1}, {obj.property_id.city}"
        return None

class PropertyTaxForecastCreateSerializer(serializers.ModelSerializer):
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        write_only=True
    )
    annual_tax_increase = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, default=0)
    base_annual_tax = serializers.DecimalField(max_digits=10, decimal_places=2, required=True)

    class Meta:
        model = PropertyTaxForecast
        fields = [
            'property_id', 'name', 'start_date', 'end_date',
            'base_annual_tax', 'annual_tax_increase'
        ]

    def validate_property_id(self, value):
        if value and value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value

    def validate_annual_tax_increase(self, value):
        if value < 0:
            raise serializers.ValidationError("Annual tax increase cannot be negative")
        return value

    def validate_base_annual_tax(self, value):
        if value <= 0:
            raise serializers.ValidationError("Base annual tax must be greater than zero")
        return value

    def create(self, validated_data):
        annual_tax_increase = validated_data.pop('annual_tax_increase', Decimal('0'))
        
        # Create a new base forecast specifically for this tax forecast
        base_forecast = Forecast.objects.create(
            user=self.context['request'].user,
            name=f"Base forecast for {validated_data.get('name', 'Property Tax Forecast')}",
            forecast_type='property_tax',
            annual_tax_increase=float(annual_tax_increase),  # Forecast model expects float
            is_active=True
        )
        
        forecast = PropertyTaxForecast.objects.create(
            base_forecast=base_forecast,
            property_id=validated_data['property_id'],
            name=validated_data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
            start_date=validated_data.get('start_date'),
            end_date=validated_data.get('end_date'),
            base_annual_tax=validated_data.get('base_annual_tax'),
            is_active=True
        )
        forecast.generate_forecast_periods()
        return forecast

class PropertyTaxForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PropertyTaxForecastPeriod
        fields = ['id', 'forecast', 'period_date', 'projected_tax']

class PropertyTaxForecastSerializer(serializers.ModelSerializer):
    forecast_periods = PropertyTaxForecastPeriodSerializer(many=True, read_only=True)
    property_address = serializers.SerializerMethodField()
    base_forecast_name = serializers.CharField(source='base_forecast.name', read_only=True)
    annual_tax_increase = serializers.FloatField(source='base_forecast.annual_tax_increase', read_only=True)

    class Meta:
        model = PropertyTaxForecast
        fields = [
            'id', 'base_forecast', 'base_forecast_name', 'property_id',
            'property_address', 'original_property_tax', 'name',
            'created_at', 'start_date', 'end_date', 'is_active',
            'base_annual_tax', 'annual_tax_increase', 'forecast_periods'
        ]
        read_only_fields = ['created_at', 'forecast_periods']

    def get_property_address(self, obj):
        if obj.property_id:
            return f"{obj.property_id.address1}, {obj.property_id.city}"
        return None

    def create(self, validated_data):
        instance = super().create(validated_data)
        instance.generate_forecast_periods()
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        instance.generate_forecast_periods()
        return instance