from django.db import models
# from django.core.files.storage import default_storage
from django.conf import settings
from auth_app.models import AllUser
import os
import uuid
from django.contrib.auth import get_user_model
import logging
from .storage import S3Storage
import mimetypes

logger = logging.getLogger(__name__)

def get_file_path(instance, filename):
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4()}.{ext}"
    return f"user_files/{instance.user.id}/{instance.object_type}/{filename}"

def get_default_user():
    User = get_user_model()
    return User.objects.first().id if User.objects.exists() else None

class FileSystem(models.Model):
    OBJECT_TYPES = [
        ('general', 'General'),
        ('lease', 'Lease'),
        ('insurance', 'Insurance'),
        ('loan', 'Loan'),
        ('service', 'Service'),
        ('association_fee', 'Association Fee'),
        ('property', 'Property'),
        ('property_tax', 'Property Tax'),
        ('inspection', 'Inspection'),
        ('assets', 'Assets'),
        ('appraisal', 'Appraisal'),
        ('deed', 'Deed'),
        ('tax', 'Tax'),
        ('organization', 'Organization'),
        ('other', 'Other')
    ]

    DOCUMENT_SUBTYPES = [
        ('inspection', 'Inspection'),
        ('appraisal', 'Appraisal'),
        ('deed', 'Deed'),
        ('tax', 'Tax'),
        ('insurance', 'Insurance'),
        ('lease', 'Lease'),
        ('articles_incorporation', 'Articles of Incorporation'),
        ('articles_organization', 'Articles of Organization'),
        ('operating_agreement', 'Operating Agreement'),
        ('bylaws', 'Bylaws'),
        ('tax_return', 'Tax Return'),
        ('annual_report', 'Annual Report'),
        ('business_license', 'Business License'),
        ('meeting_minutes', 'Meeting Minutes'),
        ('receipt', 'Receipt'),
        ('invoice', 'Invoice'),
        ('warranty_document', 'Warranty Document'),
        ('user_manual', 'User Manual'),
        ('photo', 'Photo'),
        ('inspection_report', 'Inspection Report'),
        ('other', 'Other')
    ]

    user = models.ForeignKey(
        'auth_app.AllUser',
        on_delete=models.CASCADE,
        db_constraint=True,
        related_name='files'  
    )
    property_id = models.ForeignKey(
        'property.Property',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='document_files',
        db_column='property_id'
    )
    file_name = models.CharField(max_length=255)
    file_path = models.FileField(
        upload_to=get_file_path,
        max_length=255,
        storage=S3Storage()
    )
    file_type = models.CharField(max_length=100)
    file_size = models.IntegerField()
    document_subtype = models.CharField(
        max_length=50,
        choices=DOCUMENT_SUBTYPES,
        default='other'
    )

    object_type = models.CharField(max_length=50, choices=OBJECT_TYPES)
    object_id = models.IntegerField(null=True, blank=True)

    description = models.TextField(blank=True)
    tags = models.CharField(max_length=255, blank=True)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['object_type', 'object_id']),
            models.Index(fields=['user', 'object_type']),
        ]
        verbose_name_plural = "Files"

    def __str__(self):
        return f"{self.file_name} ({self.object_type})"

    def delete(self, *args, **kwargs):
        logger = logging.getLogger(__name__)

        try:
            logger.info(f"Deleting file record: {self.id} - {self.file_name}")

            if self.file_path:
                try:
                    self.file_path.storage.delete(self.file_path.name)
                    logger.info(f"Successfully deleted file from S3: {self.file_path.name}")
                except Exception as e:
                    logger.error(f"Error deleting file from S3: {str(e)}")

            if self.object_type == 'lease':
                from lease.models import LeaseScanResult
                LeaseScanResult.objects.filter(file=self).delete()
                logger.info(f"Deleted related LeaseScanResult records")
            elif self.object_type == 'insurance':
                from insurance.models import InsuranceScanResult
                InsuranceScanResult.objects.filter(file=self).delete()
                logger.info(f"Deleted related InsuranceScanResult records")
            elif self.object_type == 'service':
                from services.models import ServiceScanResult
                ServiceScanResult.objects.filter(file=self).delete()
                logger.info(f"Deleted related ServiceScanResult records")
            elif self.object_type == 'association_fee':
                from association.models import AssociationScanResult
                AssociationScanResult.objects.filter(file=self).delete()
                logger.info(f"Deleted related AssociationScanResult records")
            elif self.object_type == 'property_tax':
                from property_taxes.models import PropertyTaxScanResult
                PropertyTaxScanResult.objects.filter(file=self).delete()
                logger.info(f"Deleted related PropertyTaxScanResult records")

            from filesystem.models import PropertyFileRelation
            relations = PropertyFileRelation.objects.filter(file=self)
            if relations.exists():
                logger.info(f"Deleting {relations.count()} PropertyFileRelation records")
                relations.delete()

            logger.info(f"Deleting file record from database")
            super().delete(*args, **kwargs)
            logger.info(f"File {self.id} successfully deleted")
        except Exception as e:
            logger.error(f"Error in FileSystem.delete(): {str(e)}")
            raise e

    def save(self, *args, **kwargs):
        if not self.pk:  # Only on creation
            # Get file size
            if hasattr(self.file_path, 'size'):
                self.file_size = self.file_path.size
            elif hasattr(self.file_path, 'file') and hasattr(self.file_path.file, 'size'):
                self.file_size = self.file_path.file.size
            elif hasattr(self.file_path, '_file'):
                # For InMemoryUploadedFile and TemporaryUploadedFile
                self.file_size = self.file_path._file.size
            else:
                # Last resort: read the file to get its size
                try:
                    file_content = self.file_path.read()
                    self.file_size = len(file_content)
                    # Reset file pointer
                    if hasattr(self.file_path, 'seek'):
                        self.file_path.seek(0)
                except Exception as e:
                    logger.error(f"Error determining file size: {str(e)}")
                    raise ValueError("Could not determine file size")
            
            # Set file name if not already set
            if not self.file_name:
                self.file_name = os.path.basename(self.file_path.name)
            
            # Set file type if not already set
            if not self.file_type:
                self.file_type = mimetypes.guess_type(self.file_name)[0] or 'application/octet-stream'

        super().save(*args, **kwargs)

    @property
    def file_url(self):
        if self.file_path:
            return self.file_path.storage.url(self.file_path.name)
        return None

    @property
    def property_obj(self):
        return self.property_id

    @property
    def related_obj(self):
        if not self.object_id:
            return None

        if self.object_type == 'lease':
            from lease.models import Lease
            return Lease.objects.filter(id=self.object_id).first()
        elif self.object_type == 'insurance':
            from insurance.models import Insurance
            return Insurance.objects.filter(id=self.object_id).first()
        elif self.object_type == 'loan':
            from loans.models import MultiPropertyLoan
            return MultiPropertyLoan.objects.filter(id=self.object_id).first()
        elif self.object_type == 'service':
            from services.models import Service
            return Service.objects.filter(id=self.object_id).first()
        elif self.object_type == 'association_fee':
            from association.models import AssociationFee
            return AssociationFee.objects.filter(id=self.object_id).first()
        elif self.object_type == 'property_tax':
            from property_taxes.models import PropertyTax
            return PropertyTax.objects.filter(id=self.object_id).first()
        elif self.object_type == 'assets':
            from assets.models import Asset, Warranty, ServiceRecord
            # Check different asset-related models based on object_id
            # This could be Asset, Warranty, or ServiceRecord
            # First try Asset, then fallback to other models
            from assets.models import Asset
            asset = Asset.objects.filter(id=self.object_id).first()
            if asset:
                return asset
            
            from assets.models import Warranty
            warranty = Warranty.objects.filter(id=self.object_id).first()
            if warranty:
                return warranty
                
            from assets.models import ServiceRecord
            return ServiceRecord.objects.filter(id=self.object_id).first()

        return None

    def process_document(self):
        if not self.file_path:
            return

        try:
            if self.object_type == 'lease':
                from lease.models import LeaseScanResult
                LeaseScanResult.objects.create(
                    user=self.user,
                    file=self,
                    property=self.related_obj
                )
            elif self.object_type == 'insurance':
                from insurance.models import InsuranceScanResult
                InsuranceScanResult.objects.create(
                    user=self.user,
                    file=self,
                    property=self.related_obj
                )
            elif self.object_type == 'service':
                from services.models import ServiceScanResult
                ServiceScanResult.objects.create(
                    user=self.user,
                    file=self,
                    property=self.related_obj
                )
            elif self.object_type == 'association_fee':
                from association.models import AssociationScanResult
                AssociationScanResult.objects.create(
                    user=self.user,
                    file=self,
                    property=self.related_obj
                )
            elif self.object_type == 'property_tax':
                from property_taxes.models import PropertyTaxScanResult
                PropertyTaxScanResult.objects.create(
                    user=self.user,
                    file=self,
                    property=self.related_obj
                )

        except Exception as e:
            raise e

    @property
    def property(self):
        return self.property_id
    
    def set_property(self, property_obj):
        self.property = property_obj
        self.save()

    def related_object(self):
        return self.related_obj

class PropertyFileRelation(models.Model):
    property = models.ForeignKey('property.Property', on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    relation_type = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('property', 'file')