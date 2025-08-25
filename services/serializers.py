from rest_framework import serializers
from .models import ServiceCategory, Service, ServicePayment, ServiceScanResult
from property.serializers import PropertySerializer
from filesystem.serializers import FileSystemSerializer
import logging
from property.models import Property
from services.models import ServiceForecast, ServiceForecastPeriod
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class ServiceCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceCategory
        fields = ['id', 'name', 'description', 'created_at']
        read_only_fields = ['created_at']

    def validate(self, data):
        logger.info("Starting service category validation")
        logger.info(f"Validation data: {data}")

        request = self.context.get('request')
        if not request:
            logger.error("No request found in context")
            raise serializers.ValidationError("Request context is required")

        if not request.user:
            logger.error("No user found in request")
            raise serializers.ValidationError("User is required")

        name = data.get('name')
        if not name:
            logger.error("No name provided in data")
            raise serializers.ValidationError("Category name is required")

        try:
            existing_category = ServiceCategory.objects.filter(
                user=request.user,
                name=name
            ).first()

            if existing_category:
                logger.warning(f"Category name '{name}' already exists for user {request.user.id}")
                raise serializers.ValidationError({
                    'name': f"A category with the name '{name}' already exists"
                })
        except Exception as e:
            logger.error(f"Error checking category uniqueness: {str(e)}", exc_info=True)
            raise serializers.ValidationError({
                'name': "An error occurred while checking category uniqueness"
            })

        logger.info("Service category validation successful")
        return data

    def create(self, validated_data):
        logger.info("Starting service category creation")
        logger.info(f"Creation data: {validated_data}")

        request = self.context.get('request')
        if not request or not request.user:
            logger.error("No request or user found in context during creation")
            raise serializers.ValidationError("User context is required")

        try:
            validated_data['user'] = request.user
            logger.info(f"Adding user {request.user.id} to validated data")

            category = super().create(validated_data)
            logger.info(f"Successfully created service category with ID: {category.id}")
            return category
        except Exception as e:
            logger.error(f"Error creating service category: {str(e)}", exc_info=True)
            raise

class ServicePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServicePayment
        fields = ['id', 'service', 'due_date', 'amount', 'payment_date',
                 'payment_method', 'status', 'created_at', 'updated_at']
        read_only_fields = ['created_at', 'updated_at']

class ServiceScanResultSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    file = FileSystemSerializer(read_only=True)
    service_category = ServiceCategorySerializer(read_only=True)
    uploaded_files = serializers.SerializerMethodField()

    class Meta:
        model = ServiceScanResult
        fields = ['id', 'user', 'file', 'property', 'service_category', 
                 'provider', 'payment_amount', 'payment_frequency', 
                 'start_date', 'end_date', 'status', 'created_at', 'uploaded_files']
        read_only_fields = ['created_at']
    
    def get_uploaded_files(self, obj):
        if obj.property:
            from filesystem.models import FileSystem, PropertyFileRelation
            file_ids = PropertyFileRelation.objects.filter(
                property_id=obj.property.id
            ).values_list('file_id', flat=True)
            property_files = FileSystem.objects.filter(id__in=file_ids)
            return FileSystemSerializer(property_files, many=True).data
        return []

class ServiceForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceForecastPeriod
        fields = '__all__'

class ServiceForecastSerializer(serializers.ModelSerializer):
    forecast_periods = ServiceForecastPeriodSerializer(many=True, read_only=True)
    class Meta:
        model = ServiceForecast
        fields = '__all__'

class ServiceSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True,
        required=False
    )
    category = ServiceCategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=ServiceCategory.objects.all(),
        source='category',
        write_only=True,
        required=False
    )
    payments = ServicePaymentSerializer(many=True, read_only=True)
    scan_results = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    documents = serializers.SerializerMethodField()
    forecasts = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = [
            'id', 'property', 'property_id', 'category', 'category_id', 'provider_name', 'description',
            'start_date', 'end_date', 'payment_frequency', 'amount',
            'auto_renew', 'status', 'created_at', 'updated_at', 'payments',
            'scan_results', 'document_count', 'documents',
            'forecasts',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_status(self, obj):
        today = datetime.now().date()
        ten_days = today + timedelta(days=10)

        # Check if there's an active service for the same property and category
        active_service = Service.objects.filter(
            property=obj.property,
            category=obj.category,
            start_date__lte=today,
            end_date__gt=today
        ).exclude(id=obj.id).first()

        # If expired, check if there's an active service
        if obj.end_date and obj.end_date < today:
            if active_service:
                return "replaced"
            return "expired"
        elif obj.end_date and obj.end_date <= ten_days:
            return "deadline soon"
        elif obj.start_date and obj.start_date > today:
            return "upcoming"
        else:
            return "active"

    def get_scan_results(self, obj):
        return ServiceScanResult.objects.filter(
            property=obj.property,
            service_category=obj.category
        ).values('id', 'status', 'created_at')

    def get_document_count(self, obj):
        from filesystem.models import FileSystem
        return FileSystem.objects.filter(object_type='service', object_id=obj.id).count()

    def get_documents(self, obj):
        # Only show actual files if 'show_files' is set in context (e.g., for retrieve)
        show_files = self.context.get('show_files', False)
        if not show_files:
            return None
        from filesystem.models import FileSystem
        docs = FileSystem.objects.filter(object_type='service', object_id=obj.id)
        return FileSystemSerializer(docs, many=True, context=self.context).data

    def get_forecasts(self, obj):
        forecasts = ServiceForecast.objects.filter(original_service=obj)
        # You may want to filter by is_active, etc.
        return ServiceForecastSerializer(forecasts, many=True).data

    def validate(self, data):
        logger.info("Starting service validation")
        logger.info(f"Validation data: {data}")

        if data.get('end_date') and data.get('start_date') and data['end_date'] <= data['start_date']:
            raise serializers.ValidationError("End date must be after start date")
        
        request = self.context.get('request')
        if not request or not request.user:
            logger.error("No request or user found in context")
            raise serializers.ValidationError("Request context is required")

        property = data.get('property')
        category = data.get('category')

        if not property:
            logger.error("No property provided")
            raise serializers.ValidationError({
                'property_id': 'Property is required'
            })

        if not category:
            logger.error("No category provided")
            raise serializers.ValidationError({
                'category_id': 'Category is required'
            })

        if property.user != request.user:
            logger.error(f"Property {property.id} does not belong to user {request.user.id}")
            raise serializers.ValidationError({
                'property_id': 'You can only create services for your own properties'
            })
        
        if category.user != request.user:
            logger.error(f"Category {category.id} does not belong to user {request.user.id}")
            raise serializers.ValidationError({
                'category_id': 'You can only use your own service categories'
            })
        
        logger.info("Service validation successful")
        return data

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be positive")
        return value

    def validate_payment_frequency(self, value):
        valid_frequencies = ['monthly', 'quarterly', 'annually', 'one_time']
        if value not in valid_frequencies:
            raise serializers.ValidationError(
                f"Payment frequency must be one of: {', '.join(valid_frequencies)}"
            )
        return value
