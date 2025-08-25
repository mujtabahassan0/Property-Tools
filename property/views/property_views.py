from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from auth_app.authentication import JWTAuthentication
from property.services import FileService
from filesystem.models import FileSystem
from ..models import Property, PropertyScanResult
from ..serializers import PropertySerializer, PropertyCreateUpdateSerializer
from .base import handle_property_error, create_success_response, PropertyPermissionError, PropertyError
import logging
from werkzeug.utils import secure_filename
import os
import mimetypes
from django.conf import settings

logger = logging.getLogger(__name__)

class PropertyViewSet(viewsets.ModelViewSet):
    """ViewSet for managing property operations."""
    
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser)

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return PropertyCreateUpdateSerializer
        return PropertySerializer

    def get_queryset(self):
        return Property.objects.filter(
            user=self.request.user
        ).select_related('user').prefetch_related(
            'files',
            'document_files',
            'leases',
            'insurances',
            'amortization_entries'
        ).order_by('purchase_date')

    @handle_property_error
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save(user=request.user)

        uploaded_files = []
        files = request.FILES.getlist('property_docs') if 'property_docs' in request.FILES else []
        document_subtype = request.data.get('document_subtype')

        if files and document_subtype:
            for file in files:
                if file.name:
                    file_record = FileService.create_file_record(
                        user=request.user,
                        file=file,
                        property_instance=instance,
                        document_subtype=document_subtype
                    )
                    uploaded_files.append({
                        "id": file_record.id,
                        "file_name": file_record.file_name,
                        "file_type": file_record.file_type,
                        "file_size": file_record.file_size,
                        "file_url": file_record.file_url,
                        "created_at": file_record.created_at.isoformat()
                    })

        instance.refresh_from_db()
        serialized_data = PropertySerializer(instance).data

        headers = self.get_success_headers(serializer.data)
        return create_success_response({
            "message": "Property created successfully",
            "property": serialized_data,
            "files": uploaded_files
        }, status.HTTP_201_CREATED)

    @handle_property_error
    @action(detail=True, methods=['delete'])
    def delete_property(self, request, pk=None):
        property = self.get_object()
        if property.user != request.user:
            raise PropertyPermissionError()

        try:
            # Get counts before deletion
            m2m_files = property.files.all()
            direct_files = property.document_files.all()
            total_file_count = m2m_files.count() + direct_files.count()

            logger.info(f"Attempting to delete property ID {pk} with {m2m_files.count()} M2M files and {direct_files.count()} direct files")

            property_address = str(property)

            # Delete all associated files first
            for file in list(m2m_files) + list(direct_files):
                try:
                    logger.info(f"Deleting file: {file.file_name}")
                    file.delete()  # This will handle S3 deletion through the FileSystem model
                except Exception as e:
                    logger.error(f"Error deleting file {file.file_name}: {str(e)}")

            # Now delete the property
            scan_file = getattr(property, 'source_scan_file', None)
            super(Property, property).delete()

            # After property is deleted, check if scan_file is orphaned
            if scan_file and not Property.objects.filter(source_scan_file=scan_file).exists():
                scan_file.delete()

            logger.info(f"Successfully deleted property {property_address} with {total_file_count} files")

            return create_success_response({
                "message": f"Property deleted successfully along with {total_file_count} associated documents"
            })

        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error deleting property: {error_msg}")
            raise PropertyError(f"Error deleting property: {error_msg}")

    @handle_property_error
    @action(detail=True, methods=['put', 'patch'])
    def update_property(self, request, pk=None):
        property = self.get_object()
        if property.user != request.user:
            raise PropertyPermissionError()

        serializer = PropertyCreateUpdateSerializer(
            property,
            data=request.data,
            partial=request.method == 'PATCH'
        )

        if not serializer.is_valid():
            return create_success_response(
                {"message": serializer.errors},
                status.HTTP_400_BAD_REQUEST
            )

        updated_property = serializer.save()

        if 'property_docs' in request.FILES:
            files = request.FILES.getlist('property_docs')
            document_subtype = request.data.get('document_subtype')

            if files and document_subtype:
                for file in files:
                    if file.name:
                        file_record = FileService.create_file_record(
                            user=request.user,
                            file=file,
                            property_instance=updated_property,
                            document_subtype=document_subtype
                        )

        return create_success_response({
            "message": "Property updated successfully",
            "property": PropertySerializer(updated_property).data
        })

    @handle_property_error
    @action(detail=True, methods=['post'])
    def delete_file(self, request, pk=None):
        property = self.get_object()
        file_id = request.data.get('file_id')

        if not file_id:
            raise PropertyError("File ID is required")

        try:
            file = FileSystem.objects.get(
                id=file_id,
                property_id=property,
                user=request.user
            )
        except FileSystem.DoesNotExist:
            raise PropertyError("File not found", status.HTTP_404_NOT_FOUND)

        FileService.delete_file(file)
        return create_success_response({"message": "File deleted successfully"})

    @handle_property_error
    @action(detail=True, methods=['GET'], url_path='view_doc/(?P<file_id>[^/.]+)')
    def view_doc(self, request, pk=None, file_id=None):
        property = self.get_object()
        
        if property.user != request.user:
            raise PropertyPermissionError()

        try:
            file = FileSystem.objects.get(
                id=file_id,
                object_type='property',
                object_id=pk
            )
        except FileSystem.DoesNotExist:
            raise PropertyError("File not found", status.HTTP_404_NOT_FOUND)

        if file.user != request.user:
            raise PropertyPermissionError()

        try:
            url_data = FileService.get_presigned_url(file)
            return create_success_response(url_data)
        except Exception as e:
            logger.error(f"Error generating presigned URL: {str(e)}", exc_info=True)
            raise PropertyFileError("Error accessing file")

    @handle_property_error
    @action(detail=True, methods=['post'])
    def add_files(self, request, pk=None):
        """Add files to a property."""
        property = self.get_object()

        if property.user != request.user:
            raise PropertyPermissionError("You do not have permission to add files to this property")

        if 'property_docs' not in request.FILES:
            raise PropertyError("No files provided")

        files = request.FILES.getlist('property_docs')
        document_subtype = request.data.get('document_subtype', 'other')  # Default to 'other' if not provided

        uploaded_files = []
        errors = []

        for file in files:
            try:
                if not file.name:
                    continue

                file_type, _ = mimetypes.guess_type(file.name)
                if not file_type:
                    file_type = 'application/octet-stream'

                # Create FileSystem record with S3 storage
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=property,
                    file_name=file.name,
                    file_type=file_type,
                    file_size=file.size,
                    file_path=file,  # FileSystem model will handle S3 storage
                    document_subtype=document_subtype,
                    object_type='property',
                    object_id=property.id
                )

                # Get the S3 URL using the FileSystem model's property
                file_url = file_record.file_url

                uploaded_files.append({
                    "id": file_record.id,
                    "file_name": file_record.file_name,
                    "file_type": file_record.file_type,
                    "file_size": file_record.file_size,
                    "file_url": file_url,
                    "created_at": file_record.created_at.isoformat()
                })

            except Exception as e:
                error_msg = f"Error processing file {file.name}: {str(e)}"
                logger.error(error_msg, exc_info=True)
                errors.append(error_msg)
                continue

        if not uploaded_files:
            logger.error("No files were successfully uploaded")
            raise PropertyError("No files were successfully uploaded", errors=errors)

        return create_success_response({
            "message": "Document uploaded successfully",
            "files": uploaded_files
        }, status.HTTP_201_CREATED)

    @handle_property_error
    @action(detail=True, methods=['delete'], url_path='files/(?P<file_id>[^/.]+)')
    def delete_property_file(self, request, pk=None, file_id=None):
        """Delete a file from a property."""
        property = self.get_object()

        if property.user != request.user:
            raise PropertyPermissionError("You do not have permission to delete files from this property")

        try:
            file = FileSystem.objects.get(
                id=file_id,
                property_id=property,
                user=request.user
            )

            file_info = {
                "id": file.id,
                "name": file.file_name,
                "document_subtype": file.document_subtype
            }

            # Let the FileSystem model handle the file deletion
            file.delete()
            logger.info(f"Deleted file record from database: File ID {file_id}")

            return create_success_response({
                "message": "File deleted successfully",
                "file": file_info
            })

        except FileSystem.DoesNotExist:
            raise PropertyError("File not found or does not belong to this property", status.HTTP_404_NOT_FOUND) 