from rest_framework import serializers
from .models import (
    Package, PackageProperty, PackageObject, 
    PackageAccess, DocumentView
)
from django.utils import timezone

class PackageSerializer(serializers.ModelSerializer):
    properties_count = serializers.IntegerField(read_only=True)
    partners_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Package
        fields = [
            'id', 'name', 'description', 'status',
            'start_date', 'end_date', 'properties_count',
            'partners_count', 'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']

    def validate(self, data):
        if data.get('end_date') and data.get('start_date'):
            if data['end_date'] <= data['start_date']:
                raise serializers.ValidationError("End date must be after start date")
        return data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if data['start_date']:
            data['start_date'] = instance.start_date.strftime('%Y-%m-%d')
        if data['end_date']:
            data['end_date'] = instance.end_date.strftime('%Y-%m-%d')
        return data

class PackagePropertySerializer(serializers.ModelSerializer):
    property_details = serializers.SerializerMethodField()

    class Meta:
        model = PackageProperty
        fields = [
            'id', 'package', 'property', 'property_details',
            'include_leases', 'include_insurance', 'include_loans',
            'include_services', 'include_association_fees',
            'include_property_taxes', 'created_at'
        ]
        read_only_fields = ['created_at']

    def get_property_details(self, obj):
        return {
            'address1': obj.property.address1,
            'city': obj.property.city,
            'state': obj.property.state,
            'zip_code': obj.property.zip_code
        }

    def validate(self, data):
        if data['package'].owner != self.context['request'].user:
            raise serializers.ValidationError("You do not own this package")
        return data

class PackageObjectSerializer(serializers.ModelSerializer):
    object_details = serializers.SerializerMethodField()

    class Meta:
        model = PackageObject
        fields = [
            'id', 'package', 'object_type', 'object_id',
            'property', 'object_details', 'created_at'
        ]
        read_only_fields = ['created_at']

    def get_object_details(self, obj):
        linked_object = obj.get_linked_object()
        if not linked_object:
            return None

        if obj.object_type == 'lease':
            return {
                'tenant_name': linked_object.tenant_name,
                'monthly_rent': linked_object.monthly_rent,
                'start_date': linked_object.lease_start_date,
                'end_date': linked_object.lease_end_date
            }
        elif obj.object_type == 'insurance':
            return {
                'provider': linked_object.provider,
                'premium': linked_object.premium,
                'start_date': linked_object.policy_start_date,
                'end_date': linked_object.policy_end_date
            }
        return None

    def validate(self, data):
        if data['package'].owner != self.context['request'].user:
            raise serializers.ValidationError("You do not own this package")
        return data

class PackageAccessSerializer(serializers.ModelSerializer):
    user_details = serializers.SerializerMethodField()
    granted_by_details = serializers.SerializerMethodField()

    class Meta:
        model = PackageAccess
        fields = [
            'id', 'package', 'user', 'user_details',
            'access_type', 'granted_by', 'granted_by_details',
            'granted_at', 'expires_at', 'is_active'
        ]
        read_only_fields = ['granted_at', 'is_active']

    def get_user_details(self, obj):
        return {
            'email': obj.user.email,
            'first_name': obj.user.first_name,
            'last_name': obj.user.last_name
        }

    def get_granted_by_details(self, obj):
        if not obj.granted_by:
            return None
        return {
            'email': obj.granted_by.email,
            'first_name': obj.granted_by.first_name,
            'last_name': obj.granted_by.last_name
        }

    def validate(self, data):
        if data['package'].owner != self.context['request'].user:
            raise serializers.ValidationError("You do not own this package")
        return data

class DocumentViewSerializer(serializers.ModelSerializer):
    user_details = serializers.SerializerMethodField()
    file_details = serializers.SerializerMethodField()

    class Meta:
        model = DocumentView
        fields = [
            'id', 'package', 'user', 'user_details',
            'file', 'file_details', 'viewed_at',
            'ip_address', 'user_agent'
        ]
        read_only_fields = ['viewed_at', 'ip_address', 'user_agent']

    def get_user_details(self, obj):
        return {
            'email': obj.user.email,
            'first_name': obj.user.first_name,
            'last_name': obj.user.last_name
        }

    def get_file_details(self, obj):
        return {
            'file_name': obj.file.file_name,
            'file_type': obj.file.file_type,
            'file_size': obj.file.file_size,
            'upload_date': obj.file.upload_date
        }

class PackageShareSerializer(serializers.Serializer):
    package_id = serializers.IntegerField()
    emails = serializers.ListField(
        child=serializers.EmailField()
    )
    message = serializers.CharField(required=False, allow_blank=True)

    def validate_package_id(self, value):
        try:
            package = Package.objects.get(id=value)
            if package.owner != self.context['request'].user:
                raise serializers.ValidationError("You do not own this package")
            return value
        except Package.DoesNotExist:
            raise serializers.ValidationError("Package does not exist")

class PackageRevokeSerializer(serializers.Serializer):
    package_id = serializers.IntegerField()

    def validate_package_id(self, value):
        try:
            package = Package.objects.get(id=value)
            if package.owner != self.context['request'].user:
                raise serializers.ValidationError("You do not own this package")
            return value
        except Package.DoesNotExist:
            raise serializers.ValidationError("Package does not exist")