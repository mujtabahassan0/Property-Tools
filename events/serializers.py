from rest_framework import serializers
from django.utils import timezone
from .models import Event
from property.models import Property
import logging

logger = logging.getLogger(__name__)


class EventSerializer(serializers.ModelSerializer):
    """Serializer for Event objects with dual property/organization support"""
    
    # Computed fields for frontend
    entity_type = serializers.ReadOnlyField()
    entity_name = serializers.ReadOnlyField()
    owner_user_id = serializers.SerializerMethodField()
    property_address = serializers.SerializerMethodField()
    days_until = serializers.SerializerMethodField()
    
    class Meta:
        model = Event
        fields = [
            'id', 'title', 'description', 'event_date', 'event_type',
            'related_property', 'related_organization',
            'entity_type', 'entity_name', 'owner_user_id',
            'property_address', 'days_until',
            'source_table', 'source_id',
            'is_completed', 'completed_date', 'is_custom',
            'is_recurring', 'recurrence_pattern', 'next_occurrence',
            'created_by', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'created_by']

    def get_owner_user_id(self, obj):
        """Get the ID of the user who owns this event"""
        return obj.owner_user.id if obj.owner_user else None

    def get_property_address(self, obj):
        """Get property address for backward compatibility"""
        if obj.related_property:
            return str(obj.related_property)
        return None

    def get_days_until(self, obj):
        """Calculate days until event date"""
        if obj.event_date:
            today = timezone.now().date()
            delta = obj.event_date - today
            return delta.days
        return None

    def validate(self, data):
        """Ensure exactly one relationship is provided"""
        related_property = data.get('related_property')
        related_organization = data.get('related_organization')
        
        if not related_property and not related_organization:
            raise serializers.ValidationError(
                "Event must be related to either a property or organization"
            )
        
        if related_property and related_organization:
            raise serializers.ValidationError(
                "Event cannot be related to both property and organization"
            )
        
        return data

    def create(self, validated_data):
        """Set created_by to current user"""
        validated_data['created_by'] = self.context['request'].user
        return super().create(validated_data)


class CustomEventSerializer(serializers.ModelSerializer):
    """
    Simplified serializer for creating custom events from the frontend.
    Only requires essential fields - system fills in the rest.
    """
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='related_property'
    )
    
    class Meta:
        model = Event
        fields = [
            'title', 'description', 'event_date',
            'property_id'
        ]
    
    def validate_property_id(self, value):
        """Ensure user can only create events for their own properties"""
        if value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value
    
    def create(self, validated_data):
        """Automatically set fields for custom events"""
        validated_data['event_type'] = 'custom'
        validated_data['is_custom'] = True
        validated_data['created_by'] = self.context['request'].user
        return super().create(validated_data)


class EventUpdateSerializer(serializers.ModelSerializer):
    """
    Serializer for updating events (primarily for marking completion)
    """
    class Meta:
        model = Event
        fields = [
            'id', 'title', 'description', 'event_date', 'is_completed', 
            'completed_date'
        ]
        read_only_fields = ['id']
    
    def update(self, instance, validated_data):
        """Handle completion date logic"""
        if validated_data.get('is_completed') and not instance.is_completed:
            # Mark as completed for the first time
            validated_data['completed_date'] = timezone.now().date()
        elif not validated_data.get('is_completed', True) and instance.is_completed:
            # Mark as incomplete - clear completion date
            validated_data['completed_date'] = None
        
        return super().update(instance, validated_data) 