from __future__ import annotations
from typing import List, Dict, Optional, Any
from decimal import Decimal

from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from auth_app.models import AllUser
from django.conf import settings
from dateutil.relativedelta import relativedelta
from datetime import date
import os
import logging
from filesystem.storage import S3Storage
from filesystem.models import PropertyFileRelation

logger = logging.getLogger(__name__)

# Property scan status constants
PROPERTY_STATUS_PENDING = 'pending'
PROPERTY_STATUS_APPROVED = 'approved'
PROPERTY_STATUS_REJECTED = 'rejected'
PROPERTY_STATUS_UPCOMING = 'upcoming'

PROPERTY_STATUS_CHOICES = [
    (PROPERTY_STATUS_PENDING, 'Pending'),
    (PROPERTY_STATUS_APPROVED, 'Approved'),
    (PROPERTY_STATUS_REJECTED, 'Rejected'),
    (PROPERTY_STATUS_UPCOMING, 'Upcoming'),
]

class Property(models.Model):
    """
    Represents a real estate property with its physical and financial attributes.
    
    This model stores essential information about properties including location,
    physical characteristics, and purchase details. It also manages relationships
    with various related entities like leases, insurance, and financial forecasts.
    """
    
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        AllUser,
        on_delete=models.CASCADE,
        related_name='properties',
        help_text="The owner/user of this property"
    )
    address1 = models.CharField(max_length=255, help_text="Primary address line")
    address2 = models.CharField(max_length=255, blank=True, null=True, help_text="Secondary address line")
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=50, help_text="State name")
    zip_code = models.CharField(max_length=10, null=True, blank=True)
    purchase_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Purchase price of the property"
    )
    purchase_date = models.DateField(help_text="Date when the property was purchased")
    bedrooms = models.IntegerField(validators=[MinValueValidator(0)])
    bathrooms = models.FloatField(validators=[MinValueValidator(0)])
    square_feet = models.IntegerField(validators=[MinValueValidator(0)])
    zestimate = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        null=True,
        blank=True,
        help_text="Estimated market value"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    files = models.ManyToManyField(
        'filesystem.FileSystem',
        through='filesystem.PropertyFileRelation',
        related_name='property_files'
    )

    source_scan_file = models.ForeignKey(
        'filesystem.FileSystem',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='scanned_properties'
    )

    class Meta:
        verbose_name_plural = "Properties"
        ordering = ['purchase_date']
        indexes = [
            models.Index(fields=['purchase_date']),
            models.Index(fields=['state', 'city']),
        ]

    def __str__(self) -> str:
        """Return a string representation of the property."""
        return f"{self.address1}, {self.city}, {self.state}"

    @property
    def owner(self) -> AllUser:
        """Return the owner/user of the property."""
        return self.user

    def clean(self) -> None:
        """
        Validate the model fields.
        
        Raises:
            ValidationError: If validation fails for any field
        """
        # Convert state to title case (e.g. "New York")
        if self.state:
            self.state = self.state.title()

        if self.purchase_price <= 0:
            raise ValidationError("Purchase price must be positive")

        if self.bedrooms < 0:
            raise ValidationError("Number of bedrooms cannot be negative")

        if self.bathrooms < 0:
            raise ValidationError("Number of bathrooms cannot be negative")

        if self.square_feet <= 0:
            raise ValidationError("Square feet must be positive")

        if self.purchase_date > date.today():
            raise ValidationError("Purchase date cannot be in the future")

    def _delete_associated_files(self) -> None:
        """Delete all files associated with this property."""
        related_files = list(self.files.all())
        direct_files = list(self.document_files.all())
        all_files = related_files + direct_files

        logger.info(f"Found {len(all_files)} files to delete: {len(related_files)} from M2M, {len(direct_files)} from direct FK")

        for file in all_files:
            self._delete_single_file(file)

    def _delete_single_file(self, file) -> None:
        """
        Delete a single file and its database record.
        
        Args:
            file: The file object to delete
        """
        logger.info(f"Attempting to delete file: {file.file_name} at path: {file.file_path}")

        file_path = self._get_file_path(file)

        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
                logger.info(f"Successfully deleted physical file at {file_path}")
            except Exception as e:
                logger.error(f"Error deleting physical file {file_path}: {str(e)}")
        else:
            logger.warning(f"No valid file path found for file {file.id} - {file.file_name}")

        try:
            file.delete()
            logger.info(f"Successfully deleted file record from database")
        except Exception as e:
            logger.error(f"Error deleting file record: {str(e)}")

    def _get_file_path(self, file) -> Optional[str]:
        """
        Get the physical file path for a file object.
        
        Args:
            file: The file object
            
        Returns:
            Optional[str]: The file path if found, None otherwise
        """
        if isinstance(file.file_path, str) and os.path.exists(file.file_path):
            return file.file_path

        if hasattr(file.file_path, 'path') and os.path.exists(file.file_path.path):
            return file.file_path.path

        if file.file_path:
            potential_path = os.path.join(settings.MEDIA_ROOT, str(file.file_path))
            if os.path.exists(potential_path):
                return potential_path

        return None

    def delete(self, *args: Any, **kwargs: Any) -> None:
        """
        Delete the property and all associated files.
        
        This method ensures proper cleanup of all associated files and database records.
        """
        from .services import PropertyService
        PropertyService.delete_property(self)

    def generate_financial_forecast(self) -> None:
        """Generate financial forecasts for the property."""
        from .services import FinancialForecastService
        forecast_service = FinancialForecastService(self)
        forecast_service.generate_forecast()

    @property
    def document_files(self):
        """Return general document files associated with the property."""
        return self.files.filter(
            file_type='general',
            property_files__property=self
        )

    @property
    def management_fee_percentage(self):
        """Return the management fee percentage from active lease."""
        active_lease = self.leases.filter(
            is_active=True,
            management_fee_percentage__isnull=False
        ).first()
        return active_lease.management_fee_percentage if active_lease else None

    @property
    def monthly_rent(self):
        """Return the monthly rent from active lease."""
        active_lease = self.leases.filter(is_active=True).first()
        return active_lease.monthly_rent if active_lease else None

    @property
    def tenant_name(self):
        """Return the tenant name from active lease."""
        active_lease = self.leases.filter(is_active=True).first()
        return active_lease.tenant_name if active_lease else None

    @property
    def leases(self):
        """Return all leases associated with the property."""
        return self.lease_set.all()

    @property
    def insurances(self):
        """Return all insurance records associated with the property."""
        return self.insurance_set.all()

    @property
    def financial_forecasts(self):
        """Return all financial forecasts associated with the property."""
        return self.financialforecast_set.all()

    @property
    def lease_forecasts(self):
        """Return all lease forecasts associated with the property."""
        return self.leaseforecast_set.all()

    @property
    def insurance_forecasts(self):
        """Return all insurance forecasts associated with the property."""
        return self.insuranceforecast_set.all()

    @property
    def association_fees(self):
        """Return all association fees associated with the property."""
        return self.associationfee_set.all()

    @property
    def services(self):
        """Return all services associated with the property."""
        return self.service_set.all()

    @property
    def property_taxes(self):
        """Return all property tax records associated with the property."""
        return self.propertytax_set.all()

class PropertyImage(models.Model):
    """Model for storing property images."""
    
    property = models.ForeignKey(
        'Property',
        related_name='images',
        on_delete=models.CASCADE,
        help_text="The property this image belongs to"
    )
    image = models.ImageField(
        upload_to='property_images/',
        storage=S3Storage(),
        help_text="The property image file"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        """Return a string representation of the property image."""
        return f"Image for {self.property} uploaded at {self.uploaded_at}"

class PropertyScanResult(models.Model):
    """
    Model for storing and managing property scan results.
    
    This model handles the intermediate state between scanning a property document
    and creating an actual Property record. It includes validation and approval workflow.
    """

    user = models.ForeignKey(
        AllUser,
        on_delete=models.CASCADE,
        help_text="User who initiated the scan"
    )
    file = models.ForeignKey(
        'filesystem.FileSystem',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="The scanned document file"
    )

    address1 = models.CharField(max_length=255, help_text="Primary address line")
    address2 = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        help_text="Secondary address line"
    )
    city = models.CharField(max_length=100)
    state = models.CharField(
        max_length=50,
        help_text="Full state name (e.g. 'California')"
    )
    zip_code = models.CharField(
        max_length=10,
        null=True,
        blank=True,
        help_text="Property ZIP code"
    )
    purchase_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Purchase price from the scanned document"
    )
    purchase_date = models.DateField(help_text="Purchase date from the scanned document")
    bedrooms = models.IntegerField(validators=[MinValueValidator(0)])
    bathrooms = models.FloatField(validators=[MinValueValidator(0)])
    square_feet = models.IntegerField(validators=[MinValueValidator(0)])
    zestimate = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        null=True,
        blank=True,
        help_text="Estimated market value"
    )

    status = models.CharField(
        max_length=20,
        choices=PROPERTY_STATUS_CHOICES,
        default=PROPERTY_STATUS_PENDING,
        help_text="Current status of the scan result"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Property Scan Result"
        verbose_name_plural = "Property Scan Results"
        indexes = [
            models.Index(fields=['-created_at']),
            models.Index(fields=['status', 'user']),
        ]

    def __str__(self) -> str:
        """Return a string representation of the scan result."""
        return f"{self.address1}, {self.city} - {self.status}"

    def clean(self) -> None:
        """
        Validate the scan result data.
        
        Raises:
            ValidationError: If validation fails
        """
        # Convert state to title case (e.g. "New York")
        if self.state:
            self.state = self.state.title()
            
        if self.purchase_price <= 0:
            raise ValidationError("Purchase price must be positive")

        if self.purchase_date > date.today():
            raise ValidationError("Purchase date cannot be in the future")

    def approve_and_create_property(self) -> Property:
        """Approve the scan result and create a new Property instance."""
        from .services import PropertyScanService
        return PropertyScanService.approve_scan(self)

    @classmethod
    def bulk_approve(cls, result_ids: List[int], user_id: int) -> int:
        """Approve multiple scan results at once."""
        from .services import PropertyScanService
        return PropertyScanService.bulk_approve(result_ids, user_id)

    @classmethod
    def bulk_reject(cls, result_ids: List[int], user_id: int) -> int:
        """Reject multiple scan results at once."""
        from .services import PropertyScanService
        return PropertyScanService.bulk_reject(result_ids, user_id)

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert the scan result to a dictionary representation.
        
        Returns:
            Dict[str, Any]: Dictionary containing the scan result data
        """
        return {
            'id': self.id,
            'address1': self.address1,
            'address2': self.address2,
            'city': self.city,
            'state': self.state,
            'zip_code': self.zip_code,
            'purchase_price': str(self.purchase_price),
            'purchase_date': self.purchase_date.strftime('%Y-%m-%d') if self.purchase_date else None,
            'bedrooms': self.bedrooms,
            'bathrooms': self.bathrooms,
            'square_feet': self.square_feet,
            'status': self.status
        }