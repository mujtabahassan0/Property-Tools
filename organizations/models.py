from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import date, timedelta
import uuid
import logging

# Import Event and EventGeneratorMixin for events integration
from events.models import Event, EventGeneratorMixin

logger = logging.getLogger(__name__)

class EntityType(models.Model):
    """Pre-populated entity types for organizations"""
    CATEGORIES = [
        ('llc', 'LLC'),
        ('corporation', 'Corporation'),
        ('partnership', 'Partnership'),
        ('other', 'Other'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    category = models.CharField(max_length=20, choices=CATEGORIES)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['category', 'name']
        verbose_name = "Entity Type"
        verbose_name_plural = "Entity Types"
    
    def __str__(self):
        return self.name

class Organization(models.Model):
    """Business entities (LLCs, Corporations, etc.)"""
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('dissolved', 'Dissolved'),
        ('suspended', 'Suspended'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='organizations'
    )
    
    # Basic Information
    entity_type = models.ForeignKey(EntityType, on_delete=models.PROTECT)
    legal_name = models.CharField(max_length=255)
    dba_name = models.CharField(max_length=255, blank=True, null=True)
    state_of_formation = models.CharField(max_length=2)
    formation_date = models.DateField()
    ein = models.CharField(max_length=20, blank=True, null=True)
    state_id_number = models.CharField(max_length=50, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    
    # Address Information
    business_address_line1 = models.CharField(max_length=255, blank=True)
    business_address_line2 = models.CharField(max_length=255, blank=True)
    business_city = models.CharField(max_length=100, blank=True)
    business_state = models.CharField(max_length=2, blank=True)
    business_zip = models.CharField(max_length=20, blank=True)
    
    registered_agent_name = models.CharField(max_length=255, blank=True)
    registered_agent_address_line1 = models.CharField(max_length=255, blank=True)
    registered_agent_address_line2 = models.CharField(max_length=255, blank=True)
    registered_agent_city = models.CharField(max_length=100, blank=True)
    registered_agent_state = models.CharField(max_length=2, blank=True)
    registered_agent_zip = models.CharField(max_length=20, blank=True)
    
    mailing_address_line1 = models.CharField(max_length=255, blank=True)
    mailing_address_line2 = models.CharField(max_length=255, blank=True)
    mailing_city = models.CharField(max_length=100, blank=True)
    mailing_state = models.CharField(max_length=2, blank=True)
    mailing_zip = models.CharField(max_length=20, blank=True)
    
    # Contact Information
    primary_contact_name = models.CharField(max_length=255, blank=True)
    primary_contact_email = models.EmailField(blank=True)
    primary_contact_phone = models.CharField(max_length=20, blank=True)
    
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # File relationships
    files = models.ManyToManyField(
        'filesystem.FileSystem',
        through='OrganizationFileRelation',
        related_name='organization_files'
    )
    
    class Meta:
        ordering = ['legal_name']
        verbose_name = "Organization"
        verbose_name_plural = "Organizations"
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['legal_name']),
            models.Index(fields=['state_of_formation']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'legal_name'],
                name='unique_organization_name_per_user'
            )
        ]
    
    def __str__(self):
        return self.legal_name
    
    def clean(self):
        """Validate model fields"""
        if self.state_of_formation and len(self.state_of_formation) != 2:
            raise ValidationError("State of formation must be a two-letter code")
        
        if self.business_state and len(self.business_state) != 2:
            raise ValidationError("Business state must be a two-letter code")
        
        if self.formation_date and self.formation_date > date.today():
            raise ValidationError("Formation date cannot be in the future")
    
    def save(self, *args, **kwargs):
        # Normalize state codes to uppercase
        if self.state_of_formation:
            self.state_of_formation = self.state_of_formation.upper()
        if self.business_state:
            self.business_state = self.business_state.upper()
        if self.registered_agent_state:
            self.registered_agent_state = self.registered_agent_state.upper()
        if self.mailing_state:
            self.mailing_state = self.mailing_state.upper()
        
        super().save(*args, **kwargs)
    
    @property
    def properties_count(self):
        """Get count of properties owned by this organization"""
        return self.property_assignments.filter(is_current=True).count()
    
    @property
    def upcoming_deadlines_count(self):
        """Get count of upcoming deadlines"""
        return self.deadlines.filter(
            is_completed=False,
            is_active=True,
            due_date__gte=date.today()
        ).count()
    
    @property
    def overdue_deadlines_count(self):
        """Get count of overdue deadlines"""
        return self.deadlines.filter(
            is_completed=False,
            is_active=True,
            due_date__lt=date.today()
        ).count()
    
    @property
    def document_files(self):
        """Get all document files associated with this organization"""
        return self.files.filter(
            object_type='organization',
            organizationfilerelation__organization=self
        )

class PropertyOrganization(models.Model):
    """Property to Organization assignment relationship"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    property = models.ForeignKey(
        'property.Property',
        on_delete=models.CASCADE,
        related_name='organization_assignments'
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='property_assignments'
    )
    assigned_date = models.DateField(default=date.today)
    notes = models.TextField(blank=True)
    is_current = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-assigned_date']
        verbose_name = "Property Organization Assignment"
        verbose_name_plural = "Property Organization Assignments"
        indexes = [
            models.Index(fields=['property', 'is_current']),
            models.Index(fields=['organization']),
        ]
    
    def __str__(self):
        return f"{self.property} -> {self.organization}"
    
    def save(self, *args, **kwargs):
        # Ensure only one current assignment per property
        if self.is_current:
            PropertyOrganization.objects.filter(
                property=self.property,
                is_current=True
            ).exclude(id=self.id).update(is_current=False)
        
        super().save(*args, **kwargs)

class OrganizationDeadline(EventGeneratorMixin, models.Model):
    """Deadlines for organization compliance and filings"""
    DEADLINE_TYPES = [
        ('annual_report', 'Annual Report'),
        ('tax_return', 'Tax Return'),
        ('license_renewal', 'License Renewal'),
        ('franchise_tax', 'Franchise Tax'),
        ('other', 'Other'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='deadlines'
    )
    deadline_name = models.CharField(max_length=255)
    deadline_type = models.CharField(max_length=20, choices=DEADLINE_TYPES)
    due_date = models.DateField()
    estimated_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)]
    )
    description = models.TextField(blank=True)
    is_completed = models.BooleanField(default=False)
    completed_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['due_date']
        verbose_name = "Organization Deadline"
        verbose_name_plural = "Organization Deadlines"
        indexes = [
            models.Index(fields=['organization', 'due_date']),
            models.Index(fields=['is_completed', 'is_active']),
        ]
    
    def __str__(self):
        return f"{self.organization.legal_name} - {self.deadline_name}"
    
    def clean(self):
        """Validate deadline fields"""
        if self.due_date and self.due_date < date.today():
            raise ValidationError("Due date cannot be in the past")
        
        if self.is_completed and not self.completed_date:
            self.completed_date = date.today()
        
        if not self.is_completed:
            self.completed_date = None
    
    @property
    def is_overdue(self):
        """Check if deadline is overdue"""
        return not self.is_completed and self.due_date < date.today()
    
    @property
    def days_until_due(self):
        """Get number of days until due date"""
        if self.is_completed:
            return None
        return (self.due_date - date.today()).days

    def generate_events(self):
        """
        Generate a single organization-wide event for this deadline.
        Creates one event tied to the organization rather than duplicating across properties.
        """
        # Map deadline types to event types
        deadline_to_event_type = {
            'annual_report': 'org_annual_report',
            'tax_return': 'org_tax_return',
            'license_renewal': 'org_license_renewal',
            'franchise_tax': 'org_franchise_tax',
            'other': 'org_other',
        }
        
        event_type = deadline_to_event_type.get(self.deadline_type, 'org_other')
        
        # Create single organization event
        Event.objects.create(
            title=f"{self.deadline_name} - {self.organization.legal_name}",
            description=self.description or f"Organization {self.deadline_type.replace('_', ' ').title()} deadline",
            event_date=self.due_date,
            event_type=event_type,
            related_organization=self.organization,
            source_table=self._meta.db_table,
            source_id=str(self.pk),  # Convert UUID to string
            created_by=self.organization.user,
            is_completed=self.is_completed
        )
        
        logger.info(f"Generated organization event for deadline: {self.deadline_name}")

class OrganizationAlert(models.Model):
    """Alerts for organization deadlines and notifications"""
    ALERT_TYPES = [
        ('deadline_30_day', '30-Day Deadline Alert'),
        ('deadline_7_day', '7-Day Deadline Alert'),
        ('deadline_overdue', 'Overdue Deadline Alert'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='alerts',
        null=True,
        blank=True
    )
    deadline = models.ForeignKey(
        OrganizationDeadline,
        on_delete=models.CASCADE,
        related_name='alerts',
        null=True,
        blank=True
    )
    alert_type = models.CharField(max_length=20, choices=ALERT_TYPES)
    title = models.CharField(max_length=255)
    message = models.TextField(blank=True)
    alert_date = models.DateField()
    is_read = models.BooleanField(default=False)
    is_dismissed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-alert_date', '-created_at']
        verbose_name = "Organization Alert"
        verbose_name_plural = "Organization Alerts"
        indexes = [
            models.Index(fields=['alert_date']),
            models.Index(fields=['is_read', 'alert_date']),
            models.Index(fields=['organization', 'is_read']),
        ]
    
    def __str__(self):
        return f"{self.title} - {self.alert_date}"

class OrganizationFileRelation(models.Model):
    """Relationship between organizations and files"""
    DOCUMENT_TYPES = [
        ('articles_incorporation', 'Articles of Incorporation'),
        ('articles_organization', 'Articles of Organization'),
        ('operating_agreement', 'Operating Agreement'),
        ('bylaws', 'Bylaws'),
        ('tax_return', 'Tax Return'),
        ('annual_report', 'Annual Report'),
        ('business_license', 'Business License'),
        ('meeting_minutes', 'Meeting Minutes'),
        ('other', 'Other'),
    ]
    
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    file = models.ForeignKey('filesystem.FileSystem', on_delete=models.CASCADE)
    document_type = models.CharField(max_length=50, choices=DOCUMENT_TYPES, default='other')
    relation_type = models.CharField(max_length=50, default='organization_document')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ('organization', 'file')
        verbose_name = "Organization File Relation"
        verbose_name_plural = "Organization File Relations"

class OrganizationScanResult(models.Model):
    """AI scan results for organization documents"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='organization_scan_results'
    )
    file = models.ForeignKey(
        'filesystem.FileSystem',
        on_delete=models.CASCADE,
        related_name='organization_scan_results'
    )
    
    # Extracted organization data
    legal_name = models.CharField(max_length=255, blank=True)
    dba_name = models.CharField(max_length=255, blank=True)
    entity_type = models.CharField(max_length=100, blank=True)
    state_of_formation = models.CharField(max_length=2, blank=True)
    formation_date = models.DateField(null=True, blank=True)
    ein = models.CharField(max_length=20, blank=True)
    state_id_number = models.CharField(max_length=50, blank=True)
    
    # Address data
    business_address_line1 = models.CharField(max_length=255, blank=True)
    business_city = models.CharField(max_length=100, blank=True)
    business_state = models.CharField(max_length=2, blank=True)
    business_zip = models.CharField(max_length=20, blank=True)
    
    # Contact data
    primary_contact_name = models.CharField(max_length=255, blank=True)
    primary_contact_email = models.EmailField(blank=True)
    primary_contact_phone = models.CharField(max_length=20, blank=True)
    
    # Processing status
    is_processed = models.BooleanField(default=False)
    is_approved = models.BooleanField(default=False)
    confidence_score = models.FloatField(null=True, blank=True)
    raw_data = models.JSONField(default=dict, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = "Organization Scan Result"
        verbose_name_plural = "Organization Scan Results"
    
    def __str__(self):
        return f"Scan: {self.legal_name or 'Unknown'} - {self.created_at}"
    
    def approve_and_create_organization(self):
        """Create organization from approved scan result"""
        if self.is_approved:
            return None
        
        try:
            # Get or create entity type
            entity_type = None
            if self.entity_type:
                entity_type, created = EntityType.objects.get_or_create(
                    name=self.entity_type,
                    defaults={
                        'code': self.entity_type.upper().replace(' ', '_'),
                        'category': 'other'  # Default category
                    }
                )
            
            # Create organization
            organization = Organization.objects.create(
                user=self.user,
                entity_type=entity_type,
                legal_name=self.legal_name,
                dba_name=self.dba_name,
                state_of_formation=self.state_of_formation,
                formation_date=self.formation_date,
                ein=self.ein,
                state_id_number=self.state_id_number,
                business_address_line1=self.business_address_line1,
                business_city=self.business_city,
                business_state=self.business_state,
                business_zip=self.business_zip,
                primary_contact_name=self.primary_contact_name,
                primary_contact_email=self.primary_contact_email,
                primary_contact_phone=self.primary_contact_phone,
            )
            
            # Link the scanned file to the organization
            if self.file:
                self.file.object_type = 'organization'
                self.file.object_id = organization.id
                self.file.save()
                
                OrganizationFileRelation.objects.create(
                    organization=organization,
                    file=self.file,
                    document_type='other'
                )
            
            self.is_approved = True
            self.save()
            
            return organization
            
        except Exception as e:
            logger.error(f"Error creating organization from scan result: {str(e)}")
            raise 