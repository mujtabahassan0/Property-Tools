from rest_framework import serializers
from .models import Property, PropertyScanResult, PropertyImage
from loans.models import AmortizationEntry
from insurance.models import Insurance
from lease.models import Lease
from filesystem.models import FileSystem
from datetime import datetime, date
import logging
from decimal import Decimal
import decimal

logger = logging.getLogger(__name__)

class FileSystemSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()
    
    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_type', 'file_size', 'document_subtype', 'created_at', 'file_url']

    def get_file_url(self, obj):
        if not hasattr(obj, '_cached_file_url'):
            obj._cached_file_url = obj.file_url if obj.file_url else None
        return obj._cached_file_url

class PropertyImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PropertyImage
        fields = ['id', 'image', 'uploaded_at']

class PropertySerializer(serializers.ModelSerializer):
    current_balance = serializers.SerializerMethodField()
    active_leases = serializers.SerializerMethodField()
    active_insurances = serializers.SerializerMethodField()
    property_management = serializers.SerializerMethodField()
    files = serializers.SerializerMethodField()
    files_count = serializers.SerializerMethodField()
    user = serializers.PrimaryKeyRelatedField(read_only=True)
    images = PropertyImageSerializer(many=True, read_only=True)
    zestimate = serializers.SerializerMethodField()

    class Meta:
        model = Property
        fields = [
            'id', 'user', 'address1', 'address2', 'city', 'state', 'zip_code',
            'purchase_price', 'purchase_date', 'bedrooms', 'bathrooms',
            'square_feet', 'zestimate', 'current_balance', 'active_leases',
            'active_insurances', 'property_management', 'files', 'files_count', 'images',
            'created_at', 'updated_at'
        ]
        read_only_fields = ('user', 'created_at', 'updated_at')

    def get_files(self, obj):
        # Merge both M2M files and direct document files, return as serialized list
        m2m_files = obj.files.all()
        direct_files = obj.document_files.all()
        all_files = list(m2m_files) + list(direct_files)
        # Remove duplicates by id (if any)
        unique_files = {file.id: file for file in all_files}.values()
        return FileSystemSerializer(unique_files, many=True).data

    def get_files_count(self, obj):
        m2m_count = obj.files.count()
        direct_count = obj.document_files.count()
        return m2m_count + direct_count

    def get_current_balance(self, obj):
        # Use prefetched amortization entries
        latest_entry = next(
            (entry for entry in obj.amortization_entries.all()
             if entry.loan_type == 'allocation' and entry.payment_date <= datetime.now().date()),
            None
        )
        return latest_entry.remaining_balance if latest_entry else 0

    def get_active_leases(self, obj):
        # Use prefetched leases
        return [{
            'id': lease.id,
            'tenant_name': lease.tenant_name,
            'start_date': lease.start_date,
            'end_date': lease.end_date,
            'monthly_rent': lease.monthly_rent
        } for lease in obj.leases.all() if lease.is_active]

    def get_active_insurances(self, obj):
        # Use prefetched insurances
        today = datetime.now().date()
        return [{
            'id': insurance.id,
            'policy_start_date': insurance.policy_start_date,
            'policy_end_date': insurance.policy_end_date,
            'premium': insurance.premium
        } for insurance in obj.insurances.all() if insurance.policy_end_date >= today]

    def get_property_management(self, obj):
        # Use prefetched leases
        active_lease = next(
            (lease for lease in obj.leases.all()
             if lease.is_active and lease.management_fee_percentage is not None),
            None
        )
        if active_lease:
            return {
                'management_fee_percentage': active_lease.management_fee_percentage
            }
        return None

    def get_zestimate(self, obj):
        """Return the zestimate value from the model."""
        return obj.zestimate

class PropertyCreateUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Property
        fields = [
            'id', 'address1', 'address2', 'city', 'state', 'zip_code',
            'purchase_price', 'purchase_date', 'bedrooms', 'bathrooms',
            'square_feet', 'zestimate'
        ]

    def validate_state(self, value):
        """Validate and format state name."""
        if not value:
            raise serializers.ValidationError("State name is required")
        return value.title()

    def validate_purchase_price(self, value):
        if value <= 0:
            raise serializers.ValidationError("Purchase price must be positive")
        return value

    def validate_bedrooms(self, value):
        if value < 0:
            raise serializers.ValidationError("Number of bedrooms cannot be negative")
        return value

    def validate_bathrooms(self, value):
        if value < 0:
            raise serializers.ValidationError("Number of bathrooms cannot be negative")
        return value

    def validate_square_feet(self, value):
        if value <= 0:
            raise serializers.ValidationError("Square feet must be positive")
        return value

    def validate_purchase_date(self, value):
        if value > date.today():
            raise serializers.ValidationError("Purchase date cannot be in the future")
        return value

    def validate_zestimate(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError("Zestimate must be positive")
        return value

class PropertyScanResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = PropertyScanResult
        fields = [
            'id', 'address1', 'address2', 'city', 'state', 'zip_code',
            'purchase_price', 'purchase_date', 'bedrooms', 'bathrooms',
            'square_feet', 'status', 'zestimate'
        ]

    def validate_state(self, value):
        """Validate and format state name."""
        if not value:
            raise serializers.ValidationError("State name is required")
        return value.title()

    def validate_purchase_price(self, value):
        if value <= 0:
            raise serializers.ValidationError("Purchase price must be positive")
        return value

    def validate_zestimate(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError("Zestimate must be positive")
        return value