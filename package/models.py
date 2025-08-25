from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from enum import Enum
from auth_app.models import AllUser as User
from property.models import Property
from filesystem.models import FileSystem
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.conf import settings
from datetime import datetime

class PackageStatus(Enum):
    DRAFT = 'draft'
    SENT = 'sent'
    EXPIRED = 'expired'
    REVOKED = 'revoked'

class Package(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='owned_packages')
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=[(status.value, status.name) for status in PackageStatus],
        default=PackageStatus.DRAFT.value
    )
    start_date = models.DateField()
    end_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.status})"

    def save(self, *args, **kwargs):
        if isinstance(self.start_date, str):
            self.start_date = datetime.strptime(self.start_date, '%Y-%m-%d').date()
        if isinstance(self.end_date, str):
            self.end_date = datetime.strptime(self.end_date, '%Y-%m-%d').date()
        
        self.full_clean()
        
        super().save(*args, **kwargs)

    def check_status(self):
        today = timezone.now().date()
        if self.status != PackageStatus.REVOKED.value:
            if today > self.end_date:
                self.status = PackageStatus.EXPIRED.value
            elif today >= self.start_date and self.status == PackageStatus.DRAFT.value:
                self.status = PackageStatus.SENT.value
            self.save()

    def clean(self):
        if self.end_date and self.start_date:
            if isinstance(self.end_date, str):
                self.end_date = datetime.strptime(self.end_date, '%Y-%m-%d').date()
            if isinstance(self.start_date, str):
                self.start_date = datetime.strptime(self.start_date, '%Y-%m-%d').date()
            
            if self.end_date <= self.start_date:
                raise ValidationError("End date must be after start date")

class PackageProperty(models.Model):
    package = models.ForeignKey(Package, on_delete=models.CASCADE, related_name='properties')
    property = models.ForeignKey(Property, on_delete=models.CASCADE)
    date_range_start = models.DateField()
    date_range_end = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ['package', 'property']

    def __str__(self):
        return f"{self.package.name} - {self.property.address1}"

    def clean(self):
        if self.date_range_end <= self.date_range_start:
            raise ValidationError("Property date range end must be after start")
        
        if (self.date_range_start < self.package.start_date or 
            self.date_range_end > self.package.end_date):
            raise ValidationError("Property date range must be within package dates")

class PackageObject(models.Model):
    package = models.ForeignKey(Package, on_delete=models.CASCADE, related_name='shared_objects')
    object_type = models.CharField(max_length=50)
    object_id = models.IntegerField(null=True, blank=True)
    date_range_start = models.DateField()
    date_range_end = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.package.name} - {self.object_type}"

    def clean(self):
        if self.date_range_end <= self.date_range_start:
            raise ValidationError("Object date range end must be after start")
        
        if (self.date_range_start < self.package.start_date or 
            self.date_range_end > self.package.end_date):
            raise ValidationError("Object date range must be within package dates")

class PackageAccess(models.Model):
    package = models.ForeignKey(Package, on_delete=models.CASCADE, related_name='access_grants')
    partner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='package_access')
    email = models.EmailField()
    status = models.CharField(
        max_length=20,
        choices=[
            ('upcoming', 'Upcoming'),
            ('accepted', 'Accepted'),
            ('declined', 'Declined')
        ],
        default='upcoming'
    )
    invite_token = models.CharField(max_length=100, unique=True)
    invite_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_accessed = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ['package', 'email']

    def __str__(self):
        return f"{self.email} - {self.package.name}"

    def generate_invite_token(self):
        import secrets
        self.invite_token = secrets.token_urlsafe(32)

class DocumentView(models.Model):
    package = models.ForeignKey(Package, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    file = models.ForeignKey(FileSystem, on_delete=models.CASCADE)
    viewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-viewed_at']
        unique_together = ['package', 'user', 'file']

    def __str__(self):
        return f"{self.user.email} viewed {self.file.file_name}"