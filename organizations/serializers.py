from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import (
    EntityType, Organization, PropertyOrganization, 
    OrganizationDeadline, OrganizationAlert, 
    OrganizationFileRelation, OrganizationScanResult
)
from property.models import Property
from filesystem.models import FileSystem

User = get_user_model()

class EntityTypeSerializer(serializers.ModelSerializer):
    """Serializer for EntityType model"""
    
    class Meta:
        model = EntityType
        fields = [
            'id', 'name', 'code', 'category', 'description', 
            'is_active', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']

class OrganizationListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for organization list views"""
    entity_type_name = serializers.CharField(source='entity_type.name', read_only=True)
    properties_count = serializers.ReadOnlyField()
    upcoming_deadlines_count = serializers.ReadOnlyField()
    overdue_deadlines_count = serializers.ReadOnlyField()
    
    class Meta:
        model = Organization
        fields = [
            'id', 'legal_name', 'dba_name', 'entity_type_name', 
            'state_of_formation', 'status', 'business_city', 
            'business_state', 'primary_contact_name', 
            'primary_contact_email', 'primary_contact_phone',
            'properties_count', 'upcoming_deadlines_count', 
            'overdue_deadlines_count', 'created_at'
        ]

class OrganizationDetailSerializer(serializers.ModelSerializer):
    """Full serializer for organization detail views"""
    entity_type_name = serializers.CharField(source='entity_type.name', read_only=True)
    properties_count = serializers.ReadOnlyField()
    upcoming_deadlines_count = serializers.ReadOnlyField()
    overdue_deadlines_count = serializers.ReadOnlyField()
    
    class Meta:
        model = Organization
        fields = [
            'id', 'entity_type', 'entity_type_name', 'legal_name', 'dba_name',
            'state_of_formation', 'formation_date', 'ein', 'state_id_number',
            'status', 'business_address_line1', 'business_address_line2',
            'business_city', 'business_state', 'business_zip',
            'registered_agent_name', 'registered_agent_address_line1',
            'registered_agent_address_line2', 'registered_agent_city',
            'registered_agent_state', 'registered_agent_zip',
            'mailing_address_line1', 'mailing_address_line2',
            'mailing_city', 'mailing_state', 'mailing_zip',
            'primary_contact_name', 'primary_contact_email',
            'primary_contact_phone', 'notes', 'is_active',
            'properties_count', 'upcoming_deadlines_count',
            'overdue_deadlines_count', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

class OrganizationCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating organizations"""
    
    class Meta:
        model = Organization
        fields = [
            'entity_type', 'legal_name', 'dba_name', 'state_of_formation',
            'formation_date', 'ein', 'state_id_number', 'status',
            'business_address_line1', 'business_address_line2',
            'business_city', 'business_state', 'business_zip',
            'registered_agent_name', 'registered_agent_address_line1',
            'registered_agent_address_line2', 'registered_agent_city',
            'registered_agent_state', 'registered_agent_zip',
            'mailing_address_line1', 'mailing_address_line2',
            'mailing_city', 'mailing_state', 'mailing_zip',
            'primary_contact_name', 'primary_contact_email',
            'primary_contact_phone', 'notes'
        ]
    
    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)

class PropertyOrganizationSerializer(serializers.ModelSerializer):
    """Serializer for property-organization assignments"""
    property_address = serializers.CharField(source='property.__str__', read_only=True)
    property_purchase_price = serializers.DecimalField(
        source='property.purchase_price', 
        max_digits=12, 
        decimal_places=2, 
        read_only=True
    )
    organization_name = serializers.CharField(source='organization.legal_name', read_only=True)
    
    class Meta:
        model = PropertyOrganization
        fields = [
            'id', 'property', 'property_address', 'property_purchase_price',
            'organization', 'organization_name', 'assigned_date', 
            'notes', 'is_current', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']
    
    def validate(self, data):
        """Ensure user owns the property"""
        user = self.context['request'].user
        property_obj = data.get('property')
        
        if property_obj and property_obj.user != user:
            raise serializers.ValidationError(
                "You can only assign properties you own."
            )
        
        return data

class OrganizationDeadlineSerializer(serializers.ModelSerializer):
    """Serializer for organization deadlines"""
    is_overdue = serializers.ReadOnlyField()
    days_until_due = serializers.ReadOnlyField()
    organization_name = serializers.CharField(source='organization.legal_name', read_only=True)
    
    class Meta:
        model = OrganizationDeadline
        fields = [
            'id', 'organization', 'organization_name', 'deadline_name',
            'deadline_type', 'due_date', 'estimated_cost',
            'description', 'is_completed', 'completed_date', 'is_active',
            'is_overdue', 'days_until_due', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
    
    def validate(self, data):
        """Custom validation for deadlines"""
        # Ensure organization is provided
        if not data.get('organization'):
            raise serializers.ValidationError(
                "Organization is required to create a deadline."
            )
        
        # Validate user owns the organization
        organization = data.get('organization')
        user = self.context['request'].user
        if organization and organization.user != user:
            raise serializers.ValidationError(
                "You can only create deadlines for organizations you own."
            )
        
        # Handle completion logic
        if data.get('is_completed') and not data.get('completed_date'):
            data['completed_date'] = timezone.now().date()
        
        if not data.get('is_completed'):
            data['completed_date'] = None
        
        return data

class OrganizationAlertSerializer(serializers.ModelSerializer):
    """Serializer for organization alerts"""
    organization_name = serializers.CharField(source='organization.legal_name', read_only=True)
    deadline_name = serializers.CharField(source='deadline.deadline_name', read_only=True)
    
    class Meta:
        model = OrganizationAlert
        fields = [
            'id', 'organization', 'organization_name', 'deadline',
            'deadline_name', 'alert_type', 'title', 'message',
            'alert_date', 'is_read', 'is_dismissed', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']

class FileSystemSerializer(serializers.ModelSerializer):
    """Basic serializer for file system objects"""
    file_url = serializers.ReadOnlyField()
    
    class Meta:
        model = FileSystem
        fields = [
            'id', 'file_name', 'file_type', 'file_size', 'file_url',
            'description', 'tags', 'is_archived', 'created_at'
        ]

class OrganizationFileRelationSerializer(serializers.ModelSerializer):
    """Serializer for organization file relationships"""
    file_details = FileSystemSerializer(source='file', read_only=True)
    
    class Meta:
        model = OrganizationFileRelation
        fields = [
            'organization', 'file', 'file_details', 'document_type',
            'relation_type', 'created_at'
        ]
        read_only_fields = ['created_at']

class OrganizationScanResultSerializer(serializers.ModelSerializer):
    """Serializer for organization scan results"""
    file_name = serializers.CharField(source='file.file_name', read_only=True)
    
    class Meta:
        model = OrganizationScanResult
        fields = [
            'id', 'file', 'file_name', 'legal_name', 'dba_name',
            'entity_type', 'state_of_formation', 'formation_date',
            'ein', 'state_id_number', 'business_address_line1',
            'business_city', 'business_state', 'business_zip',
            'primary_contact_name', 'primary_contact_email',
            'primary_contact_phone', 'is_processed', 'is_approved',
            'confidence_score', 'raw_data', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

class OrganizationScanResultUpdateSerializer(serializers.ModelSerializer):
    """Serializer for updating scan results during review"""
    
    class Meta:
        model = OrganizationScanResult
        fields = [
            'legal_name', 'dba_name', 'entity_type', 'state_of_formation',
            'formation_date', 'ein', 'state_id_number', 'business_address_line1',
            'business_city', 'business_state', 'business_zip',
            'primary_contact_name', 'primary_contact_email',
            'primary_contact_phone'
        ]

# Nested serializers for complex views
class OrganizationWithDeadlinesSerializer(OrganizationDetailSerializer):
    """Organization serializer with nested deadlines"""
    deadlines = OrganizationDeadlineSerializer(many=True, read_only=True)
    
    class Meta(OrganizationDetailSerializer.Meta):
        fields = OrganizationDetailSerializer.Meta.fields + ['deadlines']

class OrganizationWithPropertiesSerializer(OrganizationDetailSerializer):
    """Organization serializer with nested property assignments"""
    property_assignments = PropertyOrganizationSerializer(many=True, read_only=True)
    
    class Meta(OrganizationDetailSerializer.Meta):
        fields = OrganizationDetailSerializer.Meta.fields + ['property_assignments']

class OrganizationWithFilesSerializer(OrganizationDetailSerializer):
    """Organization serializer with nested files"""
    organization_files = OrganizationFileRelationSerializer(
        source='organizationfilerelation_set', 
        many=True, 
        read_only=True
    )
    
    class Meta(OrganizationDetailSerializer.Meta):
        fields = OrganizationDetailSerializer.Meta.fields + ['organization_files']

# Dashboard and analytics serializers
class OrganizationStatsSerializer(serializers.Serializer):
    """Serializer for organization statistics"""
    total_organizations = serializers.IntegerField()
    active_organizations = serializers.IntegerField()
    total_properties_assigned = serializers.IntegerField()
    upcoming_deadlines = serializers.IntegerField()
    overdue_deadlines = serializers.IntegerField()
    recent_organizations = OrganizationListSerializer(many=True)

class DeadlineStatsSerializer(serializers.Serializer):
    """Serializer for deadline statistics"""
    total_deadlines = serializers.IntegerField()
    completed_deadlines = serializers.IntegerField()
    upcoming_deadlines = serializers.IntegerField()
    overdue_deadlines = serializers.IntegerField()
    estimated_total_cost = serializers.DecimalField(max_digits=12, decimal_places=2)

# Bulk operation serializers
class BulkPropertyAssignmentSerializer(serializers.Serializer):
    """Serializer for bulk property assignments"""
    organization_id = serializers.UUIDField()
    property_ids = serializers.ListField(
        child=serializers.IntegerField(),
        min_length=1
    )
    assigned_date = serializers.DateField(required=False)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)
    
    def validate_property_ids(self, value):
        """Validate that all properties exist and belong to the user"""
        user = self.context['request'].user
        properties = Property.objects.filter(id__in=value, user=user)
        
        if len(properties) != len(value):
            raise serializers.ValidationError(
                "Some properties don't exist or don't belong to you."
            )
        
        return value

class BulkDeadlineCreateSerializer(serializers.Serializer):
    """Serializer for bulk deadline creation"""
    organization_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1
    )
    deadline_name = serializers.CharField(max_length=255)
    deadline_type = serializers.ChoiceField(choices=OrganizationDeadline.DEADLINE_TYPES)
    due_date = serializers.DateField()
    estimated_cost = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        allow_null=True
    )
    description = serializers.CharField(required=False, allow_blank=True)
    
    def validate_organization_ids(self, value):
        """Validate that all organizations exist and belong to the user"""
        user = self.context['request'].user
        organizations = Organization.objects.filter(id__in=value, user=user)
        
        if len(organizations) != len(value):
            raise serializers.ValidationError(
                "Some organizations don't exist or don't belong to you."
            )
        
        return value 