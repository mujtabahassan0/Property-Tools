from django.db import models
from django.utils import timezone
from datetime import timedelta
import uuid
import logging
from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)


class Event(models.Model):
    """
    Central events table that stores all property-related deadlines and reminders.
    
    This model uses polymorphic relationships (source_table + source_id) to link
    back to any property object type (association fees, insurance, custom reminders, etc.)
    """
    
    EVENT_TYPES = [
        ('association_expiry', 'Association Fee Due'),
        ('insurance_expiry', 'Insurance Policy Expiry'),
        ('lease_expiry', 'Lease Expiry'),
        ('loan_payment', 'Loan Payment Due'),
        ('loan_maturity', 'Loan Maturity'),
        ('service_expiry', 'Service Contract Expiry'),
        ('property_tax_due', 'Property Tax Due'),
        ('warranty_expiry', 'Warranty Expiry'),
        ('org_annual_report', 'Organization Annual Report'),
        ('org_tax_return', 'Organization Tax Return'),
        ('org_license_renewal', 'Organization License Renewal'),
        ('org_franchise_tax', 'Organization Franchise Tax'),
        ('org_other', 'Organization Other Deadline'),
        ('payment_association_due', 'Association Payment Due'),
        ('payment_association_overdue', 'Association Payment Overdue'),
        ('payment_insurance_due', 'Insurance Payment Due'),
        ('payment_insurance_overdue', 'Insurance Payment Overdue'),
        ('payment_lease_due', 'Lease Payment Due'),
        ('payment_lease_overdue', 'Lease Payment Overdue'),
        ('payment_property_tax_due', 'Property Tax Payment Due'),
        ('payment_property_tax_overdue', 'Property Tax Payment Overdue'),
        ('payment_service_due', 'Service Payment Due'),
        ('payment_service_overdue', 'Service Payment Overdue'),
        ('payment_due', 'Payment Due'),
        ('payment_overdue', 'Payment Overdue'),
        ('custom', 'Custom Reminder'),
    ]
    
    # Core event information
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255, help_text="Event title, e.g., 'Association Fee Expiry - ABC HOA'")
    description = models.TextField(blank=True, help_text="Additional details about the event")
    event_date = models.DateField(help_text="When the event occurs")
    event_type = models.CharField(max_length=50, choices=EVENT_TYPES, help_text="Type of event")
    
    # Property relationship - now optional for organization events
    related_property = models.ForeignKey(
        'property.Property', 
        on_delete=models.CASCADE,
        related_name='events',
        null=True, blank=True,  # Now optional
        help_text="Property this event belongs to (for property-specific events)"
    )
    
    # Organization relationship - new field
    related_organization = models.ForeignKey(
        'organizations.Organization',
        on_delete=models.CASCADE,
        related_name='events', 
        null=True, blank=True,
        help_text="Organization this event belongs to (for organization-wide events)"
    )
    
    # Source tracking - links back to the original object that created this event
    source_table = models.CharField(
        max_length=50, 
        blank=True,
        help_text="Database table name of the source object (e.g., 'association_associationfee')"
    )
    source_id = models.CharField(
        max_length=50,
        null=True, 
        blank=True,
        help_text="ID of the source object that created this event (supports both integer and UUID IDs)"
    )
    
    # Event status and completion
    is_completed = models.BooleanField(
        default=False,
        help_text="Whether the user has marked this event as completed"
    )
    completed_date = models.DateField(
        null=True, 
        blank=True,
        help_text="When the event was marked as completed"
    )
    is_custom = models.BooleanField(
        default=False,
        help_text="True for manually created reminders, False for auto-generated events"
    )
    
    # Removed alert configuration to simplify the system
    
    # Future features (not implemented initially)
    is_recurring = models.BooleanField(default=False)
    recurrence_pattern = models.CharField(max_length=100, blank=True)
    next_occurrence = models.DateField(null=True, blank=True)
    
    # Audit fields
    created_by = models.ForeignKey(
        'auth_app.AllUser',
        on_delete=models.CASCADE,
        help_text="User who created this event"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['event_date', 'created_at']
        indexes = [
            models.Index(fields=['event_date']),
            models.Index(fields=['related_property', 'event_date']),
            models.Index(fields=['related_organization', 'event_date']),
            models.Index(fields=['source_table', 'source_id']),
            models.Index(fields=['created_by', 'event_date']),
            models.Index(fields=['is_completed', 'event_date']),
        ]
        constraints = [
            # Ensure exactly one relationship is set
            models.CheckConstraint(
                check=(
                    models.Q(related_property__isnull=False, related_organization__isnull=True) |
                    models.Q(related_property__isnull=True, related_organization__isnull=False)
                ),
                name='event_has_exactly_one_relationship'
            )
        ]
        verbose_name = "Event"
        verbose_name_plural = "Events"

    def __str__(self):
        return f"{self.title} - {self.event_date}"

    @property
    def days_until(self):
        """Calculate days remaining until event (negative = overdue)"""
        today = timezone.now().date()
        return (self.event_date - today).days

    @property
    def is_overdue(self):
        """Check if the event date has passed and it's not completed"""
        return self.event_date < timezone.now().date() and not self.is_completed

    @property
    def source_object(self):
        """
        Dynamically retrieve the source object that created this event.
        Returns None if source object doesn't exist or can't be found.
        """
        if not self.source_table or not self.source_id:
            return None
            
        try:
            if self.source_table == 'association_associationfee':
                from association.models import AssociationFee
                return AssociationFee.objects.get(id=int(self.source_id))
            elif self.source_table == 'insurance_insurance':
                from insurance.models import Insurance
                return Insurance.objects.get(id=int(self.source_id))
            elif self.source_table == 'property_tax':
                from property_taxes.models import PropertyTax
                return PropertyTax.objects.get(id=int(self.source_id))
            elif self.source_table == 'organizations_organizationdeadline':
                from organizations.models import OrganizationDeadline
                return OrganizationDeadline.objects.get(id=self.source_id)  # UUID, keep as string
            elif self.source_table == 'lease_lease':
                from lease.models import Lease
                return Lease.objects.get(id=int(self.source_id))
            elif self.source_table == 'assets_warranty':
                from assets.models import Warranty
                return Warranty.objects.get(id=self.source_id)  # UUID, keep as string
            elif self.source_table == 'payment_schedule':
                from payment_schedule.models import PaymentSchedule
                return PaymentSchedule.objects.get(id=self.source_id)  # UUID, keep as string
            # Add more source types as needed
        except Exception as e:
            logger.warning(f"Could not retrieve source object for event {self.id}: {e}")
            
        return None

    def mark_completed(self, completed_date=None):
        """Mark this event as completed"""
        self.is_completed = True
        self.completed_date = completed_date or timezone.now().date()
        self.save()

    def mark_incomplete(self):
        """Mark this event as not completed"""
        self.is_completed = False
        self.completed_date = None
        self.save()

    @property
    def owner_user(self):
        """Get the user who owns this event (property owner or organization owner)"""
        if self.related_property:
            return self.related_property.user
        elif self.related_organization:
            return self.related_organization.user
        return None
    
    @property 
    def related_entity(self):
        """Get the related entity (property or organization)"""
        return self.related_property or self.related_organization
    
    @property
    def entity_type(self):
        """Get the type of entity this event relates to"""
        # Check if this is a payment event (any event type starting with 'payment_')
        if self.event_type.startswith('payment_'):
            return 'payments'
        elif self.related_property:
            return 'property'
        elif self.related_organization:
            return 'organization'
        return None

    @property
    def entity_name(self):
        """Get a display name for the related entity"""
        if self.related_property:
            return str(self.related_property)  # Uses Property.__str__ method
        elif self.related_organization:
            return self.related_organization.legal_name
        return None

    def clean(self):
        """Validate that exactly one relationship is set"""
        if not self.related_property and not self.related_organization:
            raise ValidationError("Event must be related to either a property or organization")
        if self.related_property and self.related_organization:
            raise ValidationError("Event cannot be related to both property and organization")


class EventGeneratorMixin:
    """
    Mixin to add event generation capabilities to existing models.
    
    Models that inherit this mixin should implement:
    - generate_events(): Create events for this object's deadlines
    
    This mixin provides:
    - sync_events(): Safe method to synchronize events for this object
    - remove_events(): Remove all events associated with this object
    """
    
    def sync_events(self):
        """
        Safe method to synchronize events for this object.
        
        Flow:
        1. Delete all existing events linked to this object
        2. Call generate_events() to create fresh events
        3. Handle any errors gracefully without breaking main operations
        """
        try:
            # Remove existing events for this object to avoid duplicates
            Event.objects.filter(
                source_table=self._meta.db_table,  # e.g., 'association_associationfee'
                source_id=self.pk
            ).delete()
            
            # Generate new events if the method exists
            if hasattr(self, 'generate_events'):
                self.generate_events()
            else:
                logger.warning(
                    f"{self.__class__.__name__} inherits EventGeneratorMixin but doesn't implement generate_events()"
                )
                
        except Exception as e:
            # Log error but don't raise - keeps main operations working
            logger.error(f"Error syncing events for {self}: {e}")
    
    def remove_events(self):
        """
        Remove all events associated with this object.
        Used when objects are deleted or when events are no longer needed.
        """
        try:
            Event.objects.filter(
                source_table=self._meta.db_table,
                source_id=self.pk
            ).delete()
        except Exception as e:
            logger.error(f"Error removing events for {self}: {e}")

    def get_events(self):
        """
        Get all events associated with this object.
        Useful for debugging and inspection.
        """
        return Event.objects.filter(
            source_table=self._meta.db_table,
            source_id=self.pk
        ).order_by('event_date')
