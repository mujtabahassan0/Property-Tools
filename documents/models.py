from django.db import models
from django.conf import settings
from django.utils import timezone
import os
from property.models import Property
from auth_app.models import AllUser
from django.core.files.storage import default_storage

class Document(models.Model):
    DOCUMENT_TYPES = [
        ('property', 'Property Documents'),
        ('lease', 'Lease Documents'),
        ('service', 'Service Documents'),
        ('insurance', 'Insurance Documents'),
        ('loan', 'Loan Documents'),
        ('property_tax', 'Property Tax Documents'),
        ('association_fee', 'Association Fee Documents'),
    ]

    DOCUMENT_SUB_TYPES = [
        ('agreement', 'Agreement'),
        ('policy', 'Policy'),
        ('annual_statement', 'Annual Statement'),
        ('rules', 'Rules'),
        ('contract', 'Contract'),
        ('mortgage', 'Mortgage'),
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE)
    property = models.ForeignKey(Property, on_delete=models.CASCADE)
    file_name = models.CharField(max_length=255)
    file = models.FileField(upload_to='documents/', storage=default_storage)
    document_type = models.CharField(max_length=20, choices=DOCUMENT_TYPES)
    document_sub_type = models.CharField(max_length=30, choices=DOCUMENT_SUB_TYPES, null=True, blank=True)
    upload_date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-upload_date']

    def __str__(self):
        return f'{self.file_name} ({self.get_document_type_display()})'

    def delete(self, *args, **kwargs):
        if self.file:
            default_storage.delete(self.file.name)
        super().delete(*args, **kwargs)

    @classmethod
    def get_documents_by_type(cls, user, doc_type='all', property_id=None):
        query = cls.objects.filter(user=user)
        
        if property_id:
            query = query.filter(property_id=property_id)
        
        if doc_type != 'all':
            query = query.filter(document_type=doc_type)
        
        return query.order_by('-upload_date')

def handle_document_upload(file, document_type, user, property_id):
    try:
        document = Document.objects.create(
            user=user,
            property_id=property_id,
            file_name=file.name,
            file=file,
            document_type=document_type
        )
        return document
    except Exception as e:
        raise e