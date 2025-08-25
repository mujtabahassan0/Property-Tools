from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from auth_app.models import AllUser
from property.models import Property
from datetime import date, timedelta
from decimal import Decimal
import uuid
import logging

logger = logging.getLogger(__name__)


class AssetCategory(models.Model):
    """
    Hierarchical category system for organizing assets.
    Supports unlimited nesting levels for flexible organization.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, help_text="Category name")
    parent_category = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='subcategories',
        help_text="Parent category for hierarchical organization"
    )
    expected_lifespan_years = models.IntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Default expected lifespan in years"
    )
    maintenance_frequency_months = models.IntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Default maintenance frequency in months"
    )
    description = models.TextField(blank=True, help_text="Category description")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Asset Categories"
        ordering = ['name']
        indexes = [
            models.Index(fields=['parent_category', 'name']),
        ]

    def __str__(self):
        if self.parent_category:
            return f"{self.parent_category.name} > {self.name}"
        return self.name

    def clean(self):
        """Validate that category doesn't create circular reference."""
        if self.parent_category:
            current = self.parent_category
            while current:
                if current == self:
                    raise ValidationError("Category cannot be its own parent or ancestor.")
                current = current.parent_category

    @property
    def full_path(self):
        """Return the full hierarchical path of the category."""
        path = []
        current = self
        while current:
            path.insert(0, current.name)
            current = current.parent_category
        return " > ".join(path)

    @property
    def depth_level(self):
        """Return the depth level of the category in the hierarchy."""
        level = 0
        current = self.parent_category
        while current:
            level += 1
            current = current.parent_category
        return level


class Asset(models.Model):
    """
    Core asset tracking model linked to properties.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    property_obj = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='assets',
        help_text="Property this asset belongs to"
    )
    category = models.ForeignKey(
        AssetCategory,
        on_delete=models.PROTECT,
        related_name='assets',
        help_text="Asset category"
    )
    name = models.CharField(max_length=255, help_text="Asset name/description")
    brand = models.CharField(max_length=100, blank=True, help_text="Brand/manufacturer")
    model = models.CharField(max_length=100, blank=True, help_text="Model number")
    serial_number = models.CharField(max_length=100, blank=True, help_text="Serial number")
    location_description = models.CharField(
        max_length=255,
        blank=True,
        help_text="Location within property (e.g., 'Kitchen', 'Master Bedroom')"
    )
    install_date = models.DateField(null=True, blank=True, help_text="Installation date")
    purchase_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Purchase price"
    )
    current_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Current estimated value"
    )
    expected_replacement_date = models.DateField(
        null=True,
        blank=True,
        help_text="Expected replacement date (auto-calculated)"
    )
    condition_rating = models.IntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Condition rating (1-10 scale)"
    )
    notes = models.TextField(blank=True, help_text="Additional notes")
    is_active = models.BooleanField(default=True, help_text="Whether asset is active")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['property_obj', 'category', 'name']
        indexes = [
            models.Index(fields=['property_obj', 'category']),
            models.Index(fields=['expected_replacement_date']),
            models.Index(fields=['is_active', 'property_obj']),
        ]

    def __str__(self):
        return f"{self.name} ({self.property_obj})"

    def save(self, *args, **kwargs):
        """Auto-calculate expected replacement date if not set."""
        if self.install_date and self.category.expected_lifespan_years and not self.expected_replacement_date:
            self.expected_replacement_date = self.install_date + timedelta(
                days=self.category.expected_lifespan_years * 365
            )
        super().save(*args, **kwargs)

    @property
    def age_years(self):
        """Return age of asset in years."""
        if not self.install_date:
            return None
        return (date.today() - self.install_date).days / 365.25

    @property
    def replacement_status(self):
        """Return replacement status based on expected date."""
        if not self.expected_replacement_date:
            return "Unknown"
        
        today = date.today()
        days_until = (self.expected_replacement_date - today).days
        
        if days_until < 0:
            return "Overdue"
        elif days_until <= 90:
            return "Due Soon"
        elif days_until <= 365:
            return "Due This Year"
        else:
            return "Future"

    @property
    def condition_status(self):
        """Return condition status based on rating."""
        if not self.condition_rating:
            return "Unknown"
        elif self.condition_rating <= 3:
            return "Poor"
        elif self.condition_rating <= 6:
            return "Fair"
        elif self.condition_rating <= 8:
            return "Good"
        else:
            return "Excellent"

    @property
    def property(self):
        """Return the property for backward compatibility."""
        return self.property_obj


class Warranty(models.Model):
    """
    Warranty tracking for assets.
    """
    WARRANTY_TYPES = [
        ('manufacturer', 'Manufacturer'),
        ('extended', 'Extended'),
        ('labor', 'Labor'),
        ('parts', 'Parts'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(
        Asset,
        on_delete=models.CASCADE,
        related_name='warranties',
        help_text="Asset this warranty covers"
    )
    vendor_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Vendor/company providing warranty"
    )
    warranty_type = models.CharField(
        max_length=20,
        choices=WARRANTY_TYPES,
        help_text="Type of warranty"
    )
    start_date = models.DateField(help_text="Warranty start date")
    end_date = models.DateField(help_text="Warranty end date")
    coverage_description = models.TextField(blank=True, help_text="What the warranty covers")
    claim_phone = models.CharField(max_length=20, blank=True, help_text="Phone for warranty claims")
    claim_email = models.EmailField(blank=True, help_text="Email for warranty claims")
    claim_website = models.URLField(blank=True, help_text="Website for warranty claims")
    is_transferable = models.BooleanField(default=False, help_text="Can warranty be transferred")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['end_date']
        indexes = [
            models.Index(fields=['end_date']),
            models.Index(fields=['asset', 'warranty_type']),
        ]
        verbose_name_plural = "Warranties"

    def __str__(self):
        return f"{self.warranty_type.title()} warranty for {self.asset.name}"

    def clean(self):
        """Validate warranty dates."""
        if self.end_date <= self.start_date:
            raise ValidationError("End date must be after start date.")

    def generate_events(self):
        """Generate warranty expiry event"""
        if not self.end_date:
            logger.warning(f"Warranty {self.id} has no end_date, cannot generate events")
            return

        # Import here to avoid circular imports
        from events.models import Event

        try:
            Event.objects.create(
                title=f'Warranty Expiry - {self.asset.name} ({self.get_warranty_type_display()})',
                description=f'Warranty expires for {self.asset.name} at {self.asset.property_obj.address1}',
                event_date=self.end_date,
                event_type='warranty_expiry',
                related_property=self.asset.property_obj,
                source_table=self._meta.db_table,
                source_id=str(self.id),  # UUID to string
                created_by=self.asset.property_obj.user,
            )
            logger.info(f"Created event: Warranty Expiry for {self.asset.name} on {self.end_date}")
        except Exception as e:
            logger.error(f"Error creating event for Warranty {self.id}: {e}")

    def remove_events(self):
        """Remove events associated with this warranty"""
        from events.models import Event
        
        try:
            deleted_count = Event.objects.filter(
                source_table=self._meta.db_table,
                source_id=str(self.id)
            ).delete()[0]
            
            if deleted_count > 0:
                logger.info(f"Removed {deleted_count} event(s) for warranty {self.id}")
        except Exception as e:
            logger.error(f"Error removing events for warranty {self.id}: {e}")

    def sync_events(self):
        """Sync events for this warranty (remove old, create new)"""
        self.remove_events()
        self.generate_events()

    def get_events(self):
        """Get events associated with this warranty"""
        from events.models import Event
        
        return Event.objects.filter(
            source_table=self._meta.db_table,
            source_id=str(self.id)
        )

    @property
    def is_active(self):
        """Check if warranty is currently active."""
        today = date.today()
        return self.start_date <= today <= self.end_date

    @property
    def days_until_expiry(self):
        """Return days until warranty expires (negative if expired)."""
        return (self.end_date - date.today()).days

    @property
    def expiry_status(self):
        """Return expiry status."""
        today = date.today()
        if self.end_date < today:
            return "Expired"
        elif self.end_date <= today + timedelta(days=30):
            return "Expiring Soon"
        elif self.end_date <= today + timedelta(days=90):
            return "Expiring This Quarter"
        else:
            return "Active"


class ServiceRecord(models.Model):
    """
    Service history tracking for assets.
    """
    SERVICE_TYPES = [
        ('installation', 'Installation'),
        ('maintenance', 'Maintenance'),
        ('repair', 'Repair'),
        ('inspection', 'Inspection'),
        ('replacement', 'Replacement'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(
        Asset,
        on_delete=models.CASCADE,
        related_name='service_records',
        help_text="Asset this service was performed on"
    )
    vendor_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Vendor/company who performed the service"
    )
    service_type = models.CharField(
        max_length=20,
        choices=SERVICE_TYPES,
        help_text="Type of service performed"
    )
    service_date = models.DateField(help_text="Date service was performed")
    description = models.TextField(help_text="Description of work performed")
    cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Cost of service"
    )
    warranty_work = models.BooleanField(default=False, help_text="Was this warranty work?")
    next_service_due = models.DateField(null=True, blank=True, help_text="Next service due date")
    condition_before = models.IntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Asset condition before service (1-10)"
    )
    condition_after = models.IntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Asset condition after service (1-10)"
    )
    work_performed = models.TextField(blank=True, help_text="Detailed work performed")
    parts_replaced = models.TextField(blank=True, help_text="Parts replaced")
    recommendations = models.TextField(blank=True, help_text="Technician recommendations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-service_date']
        indexes = [
            models.Index(fields=['asset', '-service_date']),
            models.Index(fields=['next_service_due']),
            models.Index(fields=['service_type', 'service_date']),
        ]

    def __str__(self):
        return f"{self.service_type.title()} - {self.asset.name} ({self.service_date})"

    def save(self, *args, **kwargs):
        """Update asset condition after service if provided."""
        super().save(*args, **kwargs)
        
        # Update asset condition if condition_after is provided
        if self.condition_after and self.condition_after != self.asset.condition_rating:
            self.asset.condition_rating = self.condition_after
            self.asset.save(update_fields=['condition_rating', 'updated_at'])

    @property
    def condition_improvement(self):
        """Return condition improvement from service."""
        if self.condition_before and self.condition_after:
            return self.condition_after - self.condition_before
        return None


class MaintenanceSchedule(models.Model):
    """
    Recurring maintenance scheduling for assets.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(
        Asset,
        on_delete=models.CASCADE,
        related_name='maintenance_schedules',
        help_text="Asset this schedule applies to"
    )
    schedule_name = models.CharField(max_length=255, help_text="Schedule name/description")
    frequency_months = models.IntegerField(
        validators=[MinValueValidator(1)],
        help_text="Frequency in months"
    )
    description = models.TextField(blank=True, help_text="Maintenance description")
    estimated_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Estimated cost per service"
    )
    preferred_vendor_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Preferred vendor/company for this maintenance"
    )
    last_performed_date = models.DateField(null=True, blank=True, help_text="Last performed date")
    next_due_date = models.DateField(help_text="Next due date")
    is_active = models.BooleanField(default=True, help_text="Whether schedule is active")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['next_due_date']
        indexes = [
            models.Index(fields=['next_due_date']),
            models.Index(fields=['asset', 'is_active']),
        ]

    def __str__(self):
        return f"{self.schedule_name} - {self.asset.name}"

    def update_next_due_date(self):
        """Update next due date based on frequency."""
        if self.last_performed_date:
            self.next_due_date = self.last_performed_date + timedelta(days=self.frequency_months * 30)
        else:
            # If never performed, schedule for next month
            self.next_due_date = date.today() + timedelta(days=30)
        self.save(update_fields=['next_due_date', 'updated_at'])

    @property
    def is_overdue(self):
        """Check if maintenance is overdue."""
        return self.next_due_date < date.today()

    @property
    def days_until_due(self):
        """Return days until maintenance is due."""
        return (self.next_due_date - date.today()).days


class Alert(models.Model):
    """
    Alert system for warranty expiration, maintenance due, etc.
    """
    ALERT_TYPES = [
        ('warranty_expiry', 'Warranty Expiry'),
        ('maintenance_due', 'Maintenance Due'),
        ('replacement_due', 'Replacement Due'),
        ('inspection_due', 'Inspection Due'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        AllUser,
        on_delete=models.CASCADE,
        related_name='asset_alerts',
        help_text="User this alert is for"
    )
    asset = models.ForeignKey(
        Asset,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='alerts',
        help_text="Asset this alert relates to"
    )
    alert_type = models.CharField(max_length=30, choices=ALERT_TYPES, help_text="Type of alert")
    title = models.CharField(max_length=255, help_text="Alert title")
    message = models.TextField(blank=True, help_text="Alert message")
    alert_date = models.DateField(help_text="Date alert should be shown")
    is_read = models.BooleanField(default=False, help_text="Whether alert has been read")
    is_dismissed = models.BooleanField(default=False, help_text="Whether alert has been dismissed")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-alert_date', '-created_at']
        indexes = [
            models.Index(fields=['alert_date']),
            models.Index(fields=['user', 'is_read', 'is_dismissed']),
            models.Index(fields=['alert_type', 'alert_date']),
        ]

    def __str__(self):
        return f"{self.title} ({self.alert_type})"

    @property
    def is_urgent(self):
        """Check if alert is urgent (due within 7 days)."""
        return self.alert_date <= date.today() + timedelta(days=7)

    @property
    def priority_level(self):
        """Return priority level based on alert date."""
        days_until = (self.alert_date - date.today()).days
        if days_until < 0:
            return "Overdue"
        elif days_until <= 7:
            return "Urgent"
        elif days_until <= 30:
            return "High"
        else:
            return "Normal"
