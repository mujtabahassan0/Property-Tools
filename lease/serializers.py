from rest_framework import serializers
from .models import Lease, LeaseScanResult, LeaseForecast, LeaseForecastPeriod, DefaultLease
from property.models import Property
from filesystem.models import FileSystem
from datetime import datetime, timedelta

class FileSystemSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_type', 'file_size', 'file_path', 'file_url', 'created_at']

    def get_file_url(self, obj):
        request = self.context.get('request')
        if request and obj.file_path:
            return request.build_absolute_uri(obj.file_path.url)
        return None

class LeaseSerializer(serializers.ModelSerializer):
    property_address = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    files = serializers.SerializerMethodField()
    forecasts = serializers.SerializerMethodField()

    class Meta:
        model = Lease
        fields = [
            'id', 'property', 'property_address', 'tenant_name',
            'start_date', 'end_date', 'monthly_rent', 'security_deposit',
            'management_fee_percentage','repairs_budget_percentage', 'status', 'files', 'forecasts'
        ]

    def get_property_address(self, obj):
        return f"{obj.property.address1}, {obj.property.city}"

    def get_status(self, obj):
        today = datetime.now().date()
        ten_days = today + timedelta(days=10)

        # Check if there's an active lease for the same property
        active_lease = Lease.objects.filter(
            property=obj.property,
            start_date__lte=today,
            end_date__gt=today
        ).exclude(id=obj.id).first()

        # If expired, check if there's an active lease
        if obj.end_date < today:
            if active_lease:
                return "replaced"
            return "expired"
        elif obj.end_date <= ten_days:
            return "deadline soon"
        elif obj.start_date > today:
            return "upcoming"
        else:
            return "active"

    def get_files(self, obj):
        files = FileSystem.objects.filter(object_type='lease', object_id=obj.id)
        return FileSystemSerializer(files, many=True, context=self.context).data

    def get_forecasts(self, obj):
        forecasts = LeaseForecast.objects.filter(original_lease=obj)
        return LeaseForecastSerializer(forecasts, many=True, context=self.context).data

class LeaseCreateUpdateSerializer(serializers.ModelSerializer):
    repairs_budget_percentage = serializers.FloatField(required=False)
    document_files = serializers.PrimaryKeyRelatedField(
        queryset=FileSystem.objects.all(),
        many=True,
        required=False
    )
    tenant_name = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Lease
        fields = [
            'id', 'property', 'tenant_name', 'start_date', 'end_date',
            'monthly_rent', 'security_deposit', 'management_fee_percentage',
            'repairs_budget_percentage', 'status', 'document_files'
        ]

    def validate_property(self, value):
        user = self.context['request'].user
        if value.user != user:
            raise serializers.ValidationError("You don't have permission for this property")
        return value

    def create(self, validated_data):
        repairs_budget = validated_data.pop('repairs_budget_percentage', None)
        document_files = validated_data.pop('document_files', [])
        lease = super().create(validated_data)
        lease.repairs_budget_percentage = repairs_budget
        lease.save()
        if document_files:
            lease.document_files.set(document_files)
        lease.generate_financial_forecast(repairs_budget_percentage=repairs_budget)
        return lease

class LeaseScanResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaseScanResult
        fields = '__all__'

class LeaseScanResultCreateSerializer(serializers.ModelSerializer):
    documents = serializers.ListField(
        child=serializers.FileField(),
        write_only=True
    )
    property_list = serializers.ListField(
        child=serializers.DictField(),
        read_only=True
    )

    class Meta:
        model = LeaseScanResult
        fields = ['documents', 'property_list']

class LeaseScanApprovalSerializer(serializers.Serializer):
    result_id = serializers.IntegerField()
    property_id = serializers.IntegerField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    monthly_rent = serializers.FloatField()
    management_fee_percentage = serializers.FloatField()
    repairs_budget_percentage = serializers.FloatField(required=False)

    def validate(self, data):
        if data['end_date'] <= data['start_date']:
            raise serializers.ValidationError("End date must be after start date")
        if data['management_fee_percentage'] < 0 or data['management_fee_percentage'] > 100:
            raise serializers.ValidationError("Management fee percentage must be between 0 and 100")
        return data

class LeaseForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaseForecastPeriod
        fields = ['id', 'period_date', 'projected_rent']

class LeaseForecastSerializer(serializers.ModelSerializer):
    forecast_periods = LeaseForecastPeriodSerializer(many=True, read_only=True)
    property_address = serializers.SerializerMethodField()
    base_forecast_name = serializers.CharField(source='base_forecast.name', read_only=True)
    annual_rent_increase = serializers.FloatField(source='base_forecast.annual_rent_increase', read_only=True)
    expected_tenant_improvements = serializers.FloatField(source='base_forecast.expected_tenant_improvements', read_only=True)
    expected_leasing_commission = serializers.FloatField(source='base_forecast.expected_leasing_commission', read_only=True)
    expected_vacancy_months = serializers.IntegerField(source='base_forecast.expected_vacancy_months', read_only=True)
    management_fee_percentage = serializers.FloatField(source='base_forecast.management_fee_percentage', read_only=True)

    class Meta:
        model = LeaseForecast
        fields = [
            'id', 'name', 'property', 'property_address', 'original_lease',
            'base_forecast', 'base_forecast_name', 'tenant_name',
            'start_date', 'end_date', 'base_monthly_rent',
            'base_security_deposit', 'annual_rent_increase',
            'expected_tenant_improvements', 'expected_leasing_commission',
            'expected_vacancy_months', 'management_fee_percentage',
            'is_active', 'forecast_periods', 'created_at'
        ]

    def get_property_address(self, obj):
        return f"{obj.property.address1}, {obj.property.city}" if obj.property else None

class DefaultLeaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = DefaultLease
        fields = [
            'id', 'management_fee_percentage', 'leasing_commission_percentage',
            'tenant_improvement', 'renewal_probability_percentage',
            'vacancy_months', 'monthly_repairs_percentage',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']