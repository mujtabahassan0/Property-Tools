from django.shortcuts import render
from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.utils import timezone
from datetime import timedelta
from .models import Service, ServiceCategory, ServicePayment
from .serializers import ServiceSerializer, ServiceCategorySerializer, ServicePaymentSerializer, ServiceScanResultSerializer, FileSystemSerializer
from property.models import Property
from filesystem.models import FileSystem
import os
import logging
from django.conf import settings
import mimetypes
import PyPDF2
import json
from services.models import ServiceScanResult
from datetime import datetime
from rest_framework.parsers import MultiPartParser, FormParser
import anthropic
from dotenv import load_dotenv
from rest_framework.permissions import IsAuthenticated
from django.conf import settings
from django.core.files.storage import default_storage
from rest_framework import viewsets, status
import boto3
from django.http import StreamingHttpResponse, FileResponse
from urllib.parse import unquote
from werkzeug.utils import secure_filename
from django.core.files import File
import concurrent.futures

logger = logging.getLogger(__name__)

load_dotenv()

anthropic_client = anthropic.Anthropic(
    api_key=os.getenv('ANTHROPIC_API_KEY')
)

class ServiceCategoryViewSet(viewsets.ModelViewSet):
    serializer_class = ServiceCategorySerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        logger.info(f"Getting service categories for user {self.request.user.id}")
        return ServiceCategory.objects.filter(user=self.request.user)

    def create(self, request, *args, **kwargs):
        logger.info("Starting service category creation")
        logger.info(f"Request data: {request.data}")
        logger.info(f"User: {request.user.id}")

        try:
            serializer = self.get_serializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            headers = self.get_success_headers(serializer.data)
            logger.info(f"Successfully created service category: {serializer.data}")
            return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)
        except Exception as e:
            logger.error(f"Error in create: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def perform_create(self, serializer):
        try:
            logger.info(f"Creating service category for user {self.request.user.id}")
            logger.info(f"Request data: {self.request.data}")
            category = serializer.save(user=self.request.user)
            logger.info(f"Successfully created service category with ID: {category.id}")
        except Exception as e:
            logger.error(f"Error creating service category: {str(e)}", exc_info=True)
            raise

class ServiceViewSet(viewsets.ModelViewSet):
    serializer_class = ServiceSerializer
    permission_classes = [IsAuthenticated]

    def _get_or_create_default_category(self, user):
        """Get or create a default category for the user."""
        try:
            default_category, created = ServiceCategory.objects.get_or_create(
                user=user,
                name='General Services',
                defaults={
                    'description': 'Default category for general services'
                }
            )
            if created:
                logger.info(f"Created default category for user {user.id}")
            return default_category
        except Exception as e:
            logger.error(f"Error getting/creating default category: {str(e)}", exc_info=True)
            raise

    def get_queryset(self):
        logger.info(f"Getting services for user {self.request.user.id}")
        try:
            today = timezone.now().date()
            sixty_days = today + timedelta(days=60)
            logger.debug(f"Date range: today={today}, sixty_days={sixty_days}")

            queryset = Service.objects.filter(
                property__user=self.request.user
            ).order_by(
                'start_date'
            ).select_related('property', 'category')
            
            logger.info(f"Found {queryset.count()} services for user {self.request.user.id}")
            return queryset

        except Exception as e:
            logger.error(f"Error in get_queryset for services: {str(e)}", exc_info=True)
            raise

    def create(self, request, *args, **kwargs):


        try:
            if 'property_id' not in request.data:
                logger.error("property_id is missing from request data")
                return Response(
                    {"error": "property_id is required"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if 'category_id' not in request.data:
                logger.error("category_id is missing from request data")
                return Response(
                    {"error": "category_id is required"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer = self.get_serializer(data=request.data)
            logger.info("Serializer created")
            
            if not serializer.is_valid():
                logger.error(f"Validation errors: {serializer.errors}")
                return Response(
                    {"error": serializer.errors},
                    status=status.HTTP_400_BAD_REQUEST
                )
                
            service = serializer.save()

            # Mark previous expired services for this property and category as 'replaced'
            Service.objects.filter(
                property=service.property,
                category=service.category,
                end_date__lt=service.start_date,
                status='expired'
            ).update(status='replaced')

            # Generate financial forecast for the new service
            try:
                service.generate_financial_forecast()
            except Exception as e:
                logger.error(f"Error generating financial forecast for service: {str(e)}", exc_info=True)

            uploaded_files = []
            files = request.FILES.getlist('documents')
            if files:
                for file in files:
                    if file.name:
                        filename = secure_filename(file.name)
                        file_size = file.size
                        file_type, _ = mimetypes.guess_type(filename)
                        if not file_type:
                            file_type = 'application/octet-stream'

                        file_record = FileSystem.objects.create(
                            user=request.user,
                            property_id=service.property,
                            file_name=filename,
                            file_path=file,  # S3 storage
                            file_type=file_type,
                            file_size=file_size,
                            document_subtype=service.category.name if service.category else 'other',
                            object_type='service',
                            object_id=service.id,
                        )
                        uploaded_files.append({
                            "id": file_record.id,
                            "file_name": file_record.file_name,
                            "file_type": file_record.file_type,
                            "file_size": file_record.file_size,
                            "file_url": file_record.file_url,
                            "created_at": file_record.created_at.isoformat()
                        })

            # Build response with only provided/requested fields
            response_data = {
                "id": service.id,
                "property_id": service.property.id,
                "category_id": service.category.id,
                "provider_name": service.provider_name,
                "payment_frequency": service.payment_frequency,
                "amount": service.amount,
            }
            # Optionally add documents if any were uploaded
            if uploaded_files:
                response_data["documents"] = uploaded_files

            headers = self.get_success_headers(serializer.data)
            return Response({
                "details": {
                    "message": "Service created successfully",
                    "service": response_data
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED, headers=headers)
        except Exception as e:
            logger.error(f"Error in create: {str(e)}", exc_info=True)
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def perform_create(self, serializer):
        try:
            logger.info("Starting perform_create for service")
            logger.info(f"Serializer data: {serializer.validated_data}")
            
            service = serializer.save()
            logger.info(f"Successfully saved service with ID: {service.id}")
            
            logger.info("Starting service payment creation")
            self._create_service_payments(service)
            logger.info("Successfully created service payments")
            
        except Exception as e:
            logger.error(f"Error in perform_create: {str(e)}", exc_info=True)
            raise

    @action(detail=True, methods=['delete'])
    def delete_service(self, request, pk=None):
        logger.info(f"Starting service deletion for service ID: {pk}")
        logger.info(f"Request user: {request.user.id}")

        try:
            service = self.get_object()
            logger.info(f"Found service: {service.id}")

            if service.property.user != request.user:
                logger.error(f"User {request.user.id} does not own property {service.property.id}")
                return Response(
                    {'success': False, 'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            documents = FileSystem.objects.filter(
                object_type='service',
                object_id=service.id
            )
            
            for doc in documents:
                if doc.file_path:
                    file_path = os.path.join(settings.MEDIA_ROOT, str(doc.file_path))
                    if os.path.exists(file_path):
                        try:
                            os.remove(file_path)
                            logger.info(f"Deleted physical file: {file_path}")
                        except Exception as e:
                            logger.warning(f"Could not delete physical file {file_path}: {str(e)}")

            documents.delete()
            logger.info(f"Deleted associated documents for service {service.id}")

            service.delete()
            logger.info(f"Successfully deleted service ID: {pk}")

            return Response({
                'success': True,
                'message': 'Service successfully deleted'
            })

        except Service.DoesNotExist:
            logger.error(f"Service with ID {pk} not found")
            return Response(
                {'success': False, 'error': 'Service not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error deleting service: {str(e)}", exc_info=True)
            return Response(
                {'success': False, 'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['put', 'patch'])
    def update_service(self, request, pk=None):
        try:
            service = self.get_object()

            if service.property.user != request.user:
                return Response({
                    'success': False,
                    'error': 'Unauthorized'
                }, status=status.HTTP_403_FORBIDDEN)

            if 'property_id' in request.data:
                try:
                    property = Property.objects.get(
                        id=request.data['property_id'],
                        user=request.user
                    )
                except Property.DoesNotExist:
                    return Response(
                        {'success': False, 'error': 'Invalid property_id'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            if 'category_id' in request.data:
                try:
                    category = ServiceCategory.objects.get(
                        id=request.data['category_id'],
                        user=request.user
                    )
                except ServiceCategory.DoesNotExist:
                    return Response(
                        {'success': False, 'error': 'Invalid category_id'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            # Handle deleted_documents
            try:
                deleted_documents = request.data.get('deleted_documents', '')
                if isinstance(deleted_documents, str):
                    # Remove brackets and spaces, then split by comma
                    deleted_documents = deleted_documents.strip('[]').replace(' ', '').split(',')
                    # Convert to integers, filtering out empty strings
                    deleted_documents = [int(doc_id) for doc_id in deleted_documents if doc_id]
                
                logger.info(f"Processing deletion of documents: {deleted_documents}")
                
                # Get all files to delete in a single query
                files_to_delete = FileSystem.objects.filter(
                    id__in=deleted_documents,
                    object_type='service',
                    object_id=service.id
                )
                
                for file in files_to_delete:
                    try:
                        logger.info(f"Deleting file record: {file.id} - {file.file_name}")
                        
                        # Delete from S3 if applicable
                        if hasattr(file.file_path, 'storage') and hasattr(file.file_path.storage, 'bucket_name'):
                            logger.info(f"Deleting file from S3: {file.file_path.name}")
                            s3_client = boto3.client(
                                's3',
                                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                                region_name=settings.AWS_REGION
                            )
                            s3_key = file.file_path.name
                            logger.info(f"Deleting object from S3 - Bucket: {settings.AWS_STORAGE_BUCKET_NAME}, Key: {s3_key}")
                            s3_client.delete_object(
                                Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                                Key=s3_key
                            )
                            logger.info(f"Successfully deleted file from S3: {s3_key}")
                        else:
                            # Local file delete
                            if file.file_path and os.path.exists(str(file.file_path)):
                                os.remove(str(file.file_path))
                        
                        # Delete related records
                        ServiceScanResult.objects.filter(file=file).delete()
                        logger.info(f"Deleted related ServiceScanResult records for file {file.id}")
                        
                        # Delete the file record
                        file.delete()
                        logger.info(f"File {file.id} successfully deleted")
                        
                    except Exception as e:
                        logger.error(f"Error deleting file {file.id}: {str(e)}", exc_info=True)
                        continue
                        
            except Exception as e:
                logger.error(f"Error processing deleted_documents: {str(e)}", exc_info=True)

            # Update the instance with new data
            serializer = self.get_serializer(service, data=request.data, partial=True)
            if not serializer.is_valid():
                return Response(
                    {'success': False, 'errors': serializer.errors},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Remove deleted_documents from validated_data if present
            if 'deleted_documents' in serializer.validated_data:
                serializer.validated_data.pop('deleted_documents')

            updated_service = serializer.save()

            # Handle new document uploads
            uploaded_files = []
            files = request.FILES.getlist('documents')
            if files:
                for file in files:
                    if file.name:
                        filename = secure_filename(file.name)
                        file_size = file.size
                        file_type, _ = mimetypes.guess_type(filename)
                        if not file_type:
                            file_type = 'application/octet-stream'
                        file_record = FileSystem.objects.create(
                            user=request.user,
                            property_id=updated_service.property,
                            file_name=filename,
                            file_path=file,  # S3 storage
                            file_type=file_type,
                            file_size=file_size,
                            document_subtype=updated_service.category.name if updated_service.category else 'other',
                            object_type='service',
                            object_id=updated_service.id,
                        )
                        uploaded_files.append({
                            "id": file_record.id,
                            "file_name": file_record.file_name,
                            "file_type": file_record.file_type,
                            "file_size": file_record.file_size,
                            "file_url": file_record.file_url,
                            "created_at": file_record.created_at.isoformat()
                        })

            # Get all currently attached documents for this service
            all_docs = FileSystem.objects.filter(object_type='service', object_id=updated_service.id)
            all_docs_serialized = [
                {
                    "id": doc.id,
                    "file_name": doc.file_name,
                    "file_type": doc.file_type,
                    "file_size": doc.file_size,
                    "file_url": doc.file_url,
                    "created_at": doc.created_at.isoformat()
                }
                for doc in all_docs
            ]

            # Build response with only updated/requested fields
            response_data = {
                "id": updated_service.id,
                "property_id": updated_service.property.id,
                "category_id": updated_service.category.id,
                "provider_name": updated_service.provider_name,
                "payment_frequency": updated_service.payment_frequency,
                "amount": updated_service.amount,
                "documents": all_docs_serialized
            }

            return Response({
                "details": {
                    "message": "Service updated successfully",
                    "service": response_data
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Service.DoesNotExist:
            return Response(
                {'success': False, 'error': 'Service not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error updating service: {str(e)}", exc_info=True)
            return Response(
                {'success': False, 'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def perform_update(self, serializer):
        service = serializer.save()
        self._update_service_payments(service)

    def _create_service_payments(self, service):
        from dateutil.relativedelta import relativedelta

        try:
            logger.info(f"Creating service payments for service ID: {service.id}")
            logger.info(f"Service details - Start date: {service.start_date}, End date: {service.end_date}, Frequency: {service.payment_frequency}")

            start_date = service.start_date
            end_date = service.end_date or start_date + relativedelta(years=1)
            logger.debug(f"Payment date range: {start_date} to {end_date}")

            current_date = start_date
            payment_count = 0

            while current_date <= end_date:
                payment = ServicePayment.objects.create(
                    service=service,
                    due_date=current_date,
                    amount=service.amount
                )
                payment_count += 1
                logger.debug(f"Created payment {payment_count} for date: {current_date}")

                if service.payment_frequency == 'monthly':
                    current_date += relativedelta(months=1)
                elif service.payment_frequency == 'quarterly':
                    current_date += relativedelta(months=3)
                elif service.payment_frequency == 'annually':
                    current_date += relativedelta(years=1)
                elif service.payment_frequency == 'one_time':
                    break

            logger.info(f"Successfully created {payment_count} payments for service {service.id}")
        except Exception as e:
            logger.error(f"Error creating service payments: {str(e)}", exc_info=True)
            raise

    def _update_service_payments(self, service):
        ServicePayment.objects.filter(
            service=service,
            payment_date__isnull=True,
            due_date__gt=timezone.now().date()
        ).delete()

        self._create_service_payments(service)

    @action(detail=True, methods=['post'])
    def upload_documents(self, request, pk=None):
        try:
            service = self.get_object()
            
            if 'documents' not in request.FILES:
                return Response(
                    {'error': 'No files provided'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            files = request.FILES.getlist('documents')
            if not files:
                return Response(
                    {'error': 'No selected files'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            uploaded_files = []
            errors = []

            for file in files:
                try:
                    if not file.name:
                        continue

                    # Get file size from the InMemoryUploadedFile
                    file_size = file.size

                    file_type, _ = mimetypes.guess_type(file.name)
                    if not file_type:
                        file_type = 'application/octet-stream'

                    # Create FileSystem record
                    file_record = FileSystem.objects.create(
                        user=request.user,
                        property_id=service.property,
                        file_name=file.name,
                        file_type=file_type,
                        file_size=file_size,  # Set the actual file size
                        file_path=file,  # Django will handle the file upload to S3
                        object_type='service',
                        object_id=service.id,
                        document_subtype=service.category.name if service.category else 'other'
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
                return Response(
                    {
                        'error': 'No files were successfully uploaded',
                        'details': errors
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            response_data = {
                "details": {
                    "message": "Document uploaded successfully",
                    "files": uploaded_files
                },
                "status": "True"
            }

            logger.info(f"Successfully uploaded {len(uploaded_files)} files")
            return Response(response_data)

        except Service.DoesNotExist:
            logger.error(f"Service with ID {pk} not found")
            return Response(
                {'error': 'Service not found'},
                status=status.HTTP_404_NOT_FOUND
            )

    @action(detail=True, methods=['delete'])
    def delete_document(self, request, pk=None):
        logger.info(f"Starting document deletion for service ID: {pk}")
        logger.info(f"Request user: {request.user.id}")
        logger.info(f"Request query params: {request.query_params}")

        try:
            service = self.get_object()
            logger.info(f"Found service: {service.id}")

            if service.property.user != request.user:
                logger.error(f"User {request.user.id} does not own property {service.property.id}")
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            doc_id = request.query_params.get('doc_id')
            if not doc_id:
                logger.error("Document ID not provided in query parameters")
                return Response(
                    {'error': 'Document ID not provided'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            logger.info(f"Looking for document with ID: {doc_id}")
            
            try:
                file = FileSystem.objects.get(id=doc_id)
                logger.info(f"Found file record: {file.id}, Path: {file.file_path}")
                
                if file.user != request.user:
                    logger.error(f"File {doc_id} does not belong to user {request.user.id}")
                    return Response(
                        {'error': 'Unauthorized to delete this document'},
                        status=status.HTTP_403_FORBIDDEN
                    )

                file_path_str = str(file.file_path) if file.file_path else ''
                full_file_path = os.path.join(settings.MEDIA_ROOT, file_path_str) if file_path_str else ''
                logger.info(f"Full file path: {full_file_path}")

                if full_file_path and os.path.exists(full_file_path):
                    try:
                        os.remove(full_file_path)
                        logger.info(f"Successfully deleted physical file: {full_file_path}")
                    except Exception as e:
                        logger.error(f"Error deleting physical file: {str(e)}", exc_info=True)
                        return Response(
                            {'error': f'Error deleting physical file: {str(e)}'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR
                        )
                else:
                    logger.warning(f"Physical file not found at path: {full_file_path}")

                file.delete()
                logger.info(f"Successfully deleted file record from database")

                return Response({
                    'success': True,
                    'message': 'Document successfully deleted'
                })

            except FileSystem.DoesNotExist:
                logger.error(f"Document with ID {doc_id} not found")
                return Response(
                    {'error': 'Document not found'},
                    status=status.HTTP_404_NOT_FOUND
                )

        except Exception as e:
            logger.error(f"Error in delete_document: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['get'], url_path='view_document/(?P<doc_id>[^/.]+)')
    def view_document(self, request, pk=None, doc_id=None):
        """View a document associated with a service."""
        logger.info(f"Starting document view for service ID: {pk}, doc ID: {doc_id}, user: {request.user.id}")
        
        try:
            # Get the service and verify ownership
            service = self.get_object()
            if not service.property.user == request.user:
                logger.warning(f"Unauthorized access attempt to service document. Service ID: {pk}, User: {request.user.id}")
                return Response({
                    "details": "You do not have permission to view this document.",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            # Get the file from FileSystem
            try:
                file = FileSystem.objects.get(id=doc_id)
            except FileSystem.DoesNotExist:
                logger.error(f"Document not found. Doc ID: {doc_id}")
                return Response({
                    "details": "Document not found.",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            # Verify the file belongs to this service
            if str(file.object_id) != str(pk) or file.object_type != 'service':
                logger.warning(f"File does not belong to service. File ID: {doc_id}, Service ID: {pk}")
                return Response({
                    "details": "Document not found for this service.",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            if not file.file_path:
                logger.error(f"File path is empty. Doc ID: {doc_id}")
                return Response({
                    "details": "File not found.",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            # Check if file is stored in S3
            if hasattr(file.file_path, 'storage') and hasattr(file.file_path.storage, 'bucket_name'):
                try:
                    s3_client = boto3.client(
                        's3',
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                        region_name=settings.AWS_REGION
                    )
                    
                    # Get the S3 key (normalized path)
                    s3_key = str(file.file_path.name)
                    s3_key = s3_key.replace('\\', '/').strip('/')
                    
                    if s3_key.startswith('https://'):
                        s3_key = s3_key.split('.amazonaws.com/')[-1]
                        s3_key = unquote(s3_key)

                    if not s3_key.startswith('user_files/'):
                        s3_key = f"user_files/{s3_key}"
                    
                    logger.debug(f"Generating presigned URL for S3 key: {s3_key}")
                    
                    content_type = mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    
                    # Generate presigned URL with inline content disposition for viewing
                    presigned_url = s3_client.generate_presigned_url(
                        'get_object',
                        Params={
                            'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                            'Key': s3_key,
                            'ResponseContentType': content_type,
                            'ResponseContentDisposition': f'inline; filename="{file.file_name}"'
                        },
                        ExpiresIn=21600  # URL expires in 1 hour
                    )
                    
                    logger.debug(f"Generated presigned URL: {presigned_url}")
                    
                    return Response({
                        "details": {
                            "url": presigned_url,
                            "file_name": file.file_name,
                            "content_type": content_type
                        },
                        "status": "True"
                    }, status=status.HTTP_200_OK)
                    
                except Exception as e:
                    logger.error(f"Error generating presigned URL: {str(e)}", exc_info=True)
                    return Response({
                        "details": "Error generating view URL",
                        "status": "False"
                    }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            
            # Handle local file
            else:
                file_path = file.file_path.path
                if not os.path.exists(file_path):
                    logger.error(f"Local file not found at path: {file_path}")
                    return Response({
                        "details": "File not found.",
                        "status": "False"
                    }, status=status.HTTP_404_NOT_FOUND)
                
                response = FileResponse(
                    open(file_path, 'rb'),
                    content_type=mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream',
                    as_attachment=False,
                    filename=file.file_name
                )
                
                # Add CORS headers
                response["Access-Control-Allow-Origin"] = "*"
                response["Access-Control-Allow-Methods"] = "GET, OPTIONS"
                response["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
                
                logger.info(f"Successfully serving local file. Doc ID: {doc_id}")
                return response

        except Exception as e:
            logger.error(f"Error in view_document: {str(e)}")
            return Response({
                "details": f"Error accessing document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['post'])
    def complete_payment(self, request, pk=None):
        logger.info(f"Starting payment completion for service ID: {pk}")
        logger.info(f"Request data: {request.data}")

        try:
            service = self.get_object()
            
            if service.property.user != request.user:
                logger.error(f"User {request.user.id} does not own property {service.property.id}")
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            payment_id = request.data.get('payment_id')
            if not payment_id:
                return Response(
                    {'error': 'payment_id is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                payment = ServicePayment.objects.get(
                    id=payment_id,
                    service=service
                )
            except ServicePayment.DoesNotExist:
                return Response(
                    {'error': 'Payment not found'},
                    status=status.HTTP_404_NOT_FOUND
                )

            payment_method = request.data.get('payment_method')
            payment_date = request.data.get('payment_date', timezone.now().date())

            if not payment_method:
                return Response(
                    {'error': 'payment_method is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            payment.payment_date = payment_date
            payment.payment_method = payment_method
            payment.status = 'completed'
            payment.save()

            logger.info(f"Successfully completed payment ID: {payment_id}")
            
            return Response({
                'success': True,
                'message': 'Payment marked as completed',
                'payment': {
                    'id': payment.id,
                    'due_date': payment.due_date,
                    'payment_date': payment.payment_date,
                    'payment_method': payment.payment_method,
                    'amount': payment.amount,
                    'status': payment.status
                }
            })

        except Exception as e:
            logger.error(f"Error completing payment: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['post'])
    def bulk_complete_payments(self, request, pk=None):
        logger.info(f"Starting bulk payment completion for service ID: {pk}")
        logger.info(f"Request data: {request.data}")

        try:
            service = self.get_object()
            
            if service.property.user != request.user:
                logger.error(f"User {request.user.id} does not own property {service.property.id}")
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            payment_ids = request.data.get('payment_ids', [])
            payment_method = request.data.get('payment_method')
            payment_date = request.data.get('payment_date', timezone.now().date())

            if not payment_ids:
                return Response(
                    {'error': 'payment_ids is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not payment_method:
                return Response(
                    {'error': 'payment_method is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            payments = ServicePayment.objects.filter(
                id__in=payment_ids,
                service=service,
                status='upcoming'
            )

            updated_count = payments.update(
                payment_date=payment_date,
                payment_method=payment_method,
                status='completed'
            )

            logger.info(f"Successfully completed {updated_count} payments")
            
            updated_payments = ServicePayment.objects.filter(id__in=payment_ids)
            return Response({
                'success': True,
                'message': f'{updated_count} payments marked as completed',
                'payments': ServicePaymentSerializer(updated_payments, many=True).data
            })

        except Exception as e:
            logger.error(f"Error completing payments: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['POST'])
    def scan_service_docs(self, request):
        logger.info(f"Starting document scanning for user {request.user.id}")
        logger.info(f"Request files: {request.FILES}")
        logger.info(f"Request data: {request.data}")

        if 'documents' not in request.FILES:
            return Response(
                {'error': 'No files provided'},
                status=status.HTTP_400_BAD_REQUEST
            )

        files = request.FILES.getlist('documents')
        if not files:
            return Response(
                {'error': 'No files selected'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate file types
        allowed_types = ['application/pdf']
        invalid_files = []
        for file in files:
            content_type = file.content_type
            if content_type not in allowed_types:
                invalid_files.append({
                    'filename': file.name,
                    'error': f'Invalid file type: {content_type}. Only PDF files are allowed.'
                })
        
        if invalid_files:
            return Response({
                'error': 'Invalid file types detected',
                'invalid_files': invalid_files
            }, status=status.HTTP_400_BAD_REQUEST)

        properties = Property.objects.filter(user=request.user)
        property_list = [
            {
                "id": p.id, 
                "address": f"{p.address1}, {p.city}, {p.state}"
            } for p in properties
        ]

        # Get all service categories for the user
        categories = ServiceCategory.objects.filter(user=request.user)
        category_list = [
            {
                "id": c.id,
                "name": c.name
            } for c in categories
        ]

        results = []
        errors = []
        batch_size = 3

        def process_file(file):
            file_system = None
            try:
                user_files_dir = os.path.join(
                    settings.MEDIA_ROOT, 
                    'user_files', 
                    str(request.user.id), 
                    'services'
                )
                os.makedirs(user_files_dir, exist_ok=True)

                filename = secure_filename(file.name)
                file_path = os.path.join(user_files_dir, filename)
                default_storage.save(file_path, file)

                # Get file size from saved file
                file_size = os.path.getsize(file_path)

                text = ""
                with open(file_path, 'rb') as pdf_file:
                    pdf_reader = PyPDF2.PdfReader(pdf_file)
                    for page in pdf_reader.pages:
                        text += page.extract_text()

                if not text.strip():
                    raise ValueError("No text could be extracted from the PDF")

                message = anthropic_client.messages.create(
                    model="claude-3-sonnet-20240229",
                    max_tokens=1000,
                    messages=[{
                        "role": "user",
                        "content": f"""
                        Here are the details of properties:
                        {json.dumps(property_list, indent=2)}

                        Here are the available service categories:
                        {json.dumps(category_list, indent=2)}

                        Here is the text from the document:
                        {text}

                        Please analyze this service agreement and return a JSON object with the following fields:
                        - property_id: The ID of the property this service relates to based on address matching
                        - category_id: The ID of the most appropriate service category from the provided list
                        - provider_name: The name of the service provider
                        - description: Brief description of the services
                        - start_date: Service start date in YYYY-MM-DD format
                        - end_date: Service end date in YYYY-MM-DD format (can be null if not specified)
                        - payment_frequency: One of: monthly, quarterly, semi_annually, annually, one_time
                        - amount: The payment amount (numeric value only)

                        Return only the JSON object, no other text.
                        """
                    }]
                )
                
                response_content = message.content[0].text if isinstance(message.content, list) else message.content
                analysis = json.loads(response_content)

                # Add after getting the analysis
                if analysis.get('start_date') and not analysis.get('end_date'):
                    # If document mentions one-year warranty and has start date but no end date
                    start_date = datetime.strptime(analysis.get('start_date'), '%Y-%m-%d').date()
                    analysis['end_date'] = (start_date + timedelta(days=365)).strftime('%Y-%m-%d')

                file_type, _ = mimetypes.guess_type(filename)
                file_type = file_type or 'application/octet-stream'

                property_instance = None
                if analysis.get('property_id'):
                    try:
                        property_instance = Property.objects.get(id=analysis.get('property_id'))
                    except Property.DoesNotExist:
                        raise ValueError(f"Property with ID {analysis.get('property_id')} not found")

                if not property_instance:
                    raise ValueError(f"Could not determine property for document {filename}")

                # Get category from analysis or use default
                category_instance = None
                if analysis.get('category_id'):
                    try:
                        category_instance = ServiceCategory.objects.get(
                            id=analysis.get('category_id'),
                            user=request.user
                        )
                    except ServiceCategory.DoesNotExist:
                        logger.warning(f"Category with ID {analysis.get('category_id')} not found, using default category")
                        category_instance = None
                else:
                    logger.warning(f"No category specified in analysis, using default category")
                    category_instance = None

                with open(file_path, 'rb') as f:
                    django_file = File(f)
                    file_system = FileSystem.objects.create(
                        user=request.user,
                        property_id=property_instance,
                        file_name=filename,
                        file_type=file_type,
                        file_path=django_file,
                        object_type='service_scan'
                    )

                scan_result = ServiceScanResult.objects.create(
                    user=request.user,
                    file=file_system,
                    property=property_instance,
                    service_category=category_instance,
                    provider=analysis.get('provider_name'),
                    payment_amount=analysis.get('amount'),
                    start_date=datetime.strptime(analysis.get('start_date'), '%Y-%m-%d').date(),
                    end_date=datetime.strptime(analysis.get('end_date'), '%Y-%m-%d').date() if analysis.get('end_date') else None,
                    payment_frequency=analysis.get('payment_frequency'),
                    status='pending'
                )

                # Clean up temporary file
                if os.path.exists(file_path):
                    os.remove(file_path)

                return {
                    'id': scan_result.id,
                    'filename': filename,
                    'provider': scan_result.provider,
                    'property': scan_result.property.id,
                    'category': scan_result.service_category.id if scan_result.service_category else None,
                    'start_date': scan_result.start_date,
                    'end_date': scan_result.end_date,
                    'amount': scan_result.payment_amount,
                    'status': scan_result.status
                }

            except Exception as e:
                logger.error(f"Error processing file {file.name}: {str(e)}", exc_info=True)
                # Delete file from S3 if there's an error
                if file_system and hasattr(file_system.file_path, 'storage') and hasattr(file_system.file_path.storage, 'bucket_name'):
                    try:
                        s3_client = boto3.client(
                            's3',
                            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                            region_name=settings.AWS_REGION
                        )
                        s3_key = file_system.file_path.name
                        s3_client.delete_object(
                            Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                            Key=s3_key
                        )
                        logger.info(f"Deleted file from S3 due to error: {s3_key}")
                    except Exception as s3_error:
                        logger.error(f"Error deleting file from S3: {str(s3_error)}", exc_info=True)
                    file_system.delete()
                
                # Clean up temporary file if it exists
                if 'file_path' in locals() and os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                    except Exception as e:
                        logger.warning(f"Failed to remove temporary file {file_path}: {str(e)}")
                return {'filename': file.name, 'error': str(e)}

        # Process files in batches of 3 using threads
        for i in range(0, len(files), batch_size):
            batch = files[i:i+batch_size]
            with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as executor:
                futures = [executor.submit(process_file, file) for file in batch]
                for future in concurrent.futures.as_completed(futures):
                    result = future.result()
                    if 'error' in result:
                        errors.append(result)
                    else:
                        results.append(result)

        if not results and errors:
            return Response({
                'error': 'Failed to process any files',
                'errors': errors
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({
            'success': True,
            'message': f'Successfully processed {len(results)} documents',
            'results': results,
            'errors': errors if errors else None
        })

    @action(detail=False, methods=['POST'], url_path='scan_service_docs/(?P<scan_id>[^/.]+)/approve')
    def approve_scan(self, request, scan_id=None):
        logger.info(f"Starting scan approval for user {request.user.id}")
        logger.info(f"Scan ID: {scan_id}")
        logger.info(f"Request data: {request.data}")

        try:
            result = get_object_or_404(
                ServiceScanResult,
                id=scan_id,
                user=request.user,
                status='pending'
            )

            # Use request data if provided, else fallback to scan result
            updated_category_id = request.data.get('category_id') or (result.service_category.id if result.service_category else None)
            updated_property_id = request.data.get('property_id') or (result.property.id if result.property else None)
            updated_provider = request.data.get('provider') or request.data.get('provider_name') or result.provider
            updated_start_date = request.data.get('start_date') or (result.start_date.strftime('%Y-%m-%d') if result.start_date else None)
            updated_end_date = request.data.get('end_date') or (result.end_date.strftime('%Y-%m-%d') if result.end_date else None)
            updated_payment_frequency = request.data.get('payment_frequency') or result.payment_frequency
            updated_amount = request.data.get('amount') or result.payment_amount

            # Validate required fields
            missing_fields = []
            if not updated_category_id:
                missing_fields.append('category_id')
            if not updated_property_id:
                missing_fields.append('property_id')
            if not updated_provider:
                missing_fields.append('provider')
            if not updated_start_date:
                missing_fields.append('start_date')
            if not updated_payment_frequency:
                missing_fields.append('payment_frequency')
            if not updated_amount:
                missing_fields.append('amount')
            if missing_fields:
                return Response(
                    {'error': f'Cannot approve scan result. Missing required fields: {", ".join(missing_fields)}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validate and get the category
            try:
                category = ServiceCategory.objects.get(
                    id=updated_category_id,
                    user=request.user
                )
            except ServiceCategory.DoesNotExist:
                return Response(
                    {'error': f'Invalid category ID: {updated_category_id}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validate and get the property
            try:
                property = Property.objects.get(
                    id=updated_property_id,
                    user=request.user
                )
            except Property.DoesNotExist:
                return Response(
                    {'error': f'Invalid property ID: {updated_property_id}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Convert dates to proper format
            try:
                start_date = datetime.strptime(updated_start_date, '%Y-%m-%d').date()
            except Exception:
                return Response(
                    {'error': 'Invalid start_date format. Use YYYY-MM-DD'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            end_date = None
            if updated_end_date:
                try:
                    end_date = datetime.strptime(updated_end_date, '%Y-%m-%d').date()
                except Exception:
                    return Response(
                        {'error': 'Invalid end_date format. Use YYYY-MM-DD'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            # Update the scan result with new values
            result.service_category = category
            result.property = property
            result.provider = updated_provider
            result.start_date = start_date
            result.end_date = end_date
            result.payment_frequency = updated_payment_frequency
            result.payment_amount = updated_amount
            result.status = 'approved'
            result.save()

            # Create new service with updated values
            service = Service.objects.create(
                property=property,
                category=category,
                provider_name=updated_provider,
                start_date=start_date,
                end_date=end_date,
                payment_frequency=updated_payment_frequency or 'one_time',
                amount=updated_amount or 0,
            )

            # Mark previous expired services for this property and category as 'replaced'
            Service.objects.filter(
                property=service.property,
                category=service.category,
                end_date__lt=service.start_date,
                status='expired'
            ).update(status='replaced')

            # Link the file to the new service
            if result.file:
                result.file.object_type = 'service'
                result.file.object_id = service.id
                result.file.document_subtype = service.category.name if service.category else 'other'
                result.file.save()

            # Create service payments
            self._create_service_payments(service)

            return Response({
                'success': True,
                'message': 'Service created successfully',
                'service': {
                    'id': service.id,
                    'property_id': service.property.id,
                    'category_id': service.category.id,
                    'provider_name': service.provider_name,
                    'start_date': service.start_date,
                    'end_date': service.end_date,
                    'payment_frequency': service.payment_frequency,
                    'amount': service.amount
                }
            })

        except ServiceScanResult.DoesNotExist:
            logger.error(f"Scan result not found: {scan_id}")
            return Response(
                {'error': 'Scan result not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error approving scan: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['POST'], url_path='scan_service_docs/(?P<scan_id>[^/.]+)/reject')
    def reject_scan(self, request, scan_id=None):
        logger.info(f"Starting scan rejection for user {request.user.id}")
        logger.info(f"Scan ID: {scan_id}")

        try:
            result = get_object_or_404(
                ServiceScanResult,
                id=scan_id,
                user=request.user,
                status='pending'
            )

            # Set status to rejected first
            result.status = 'rejected'
            result.save()

            # Delete file from S3 if it exists
            if result.file and result.file.file_path:
                try:
                    s3_client = boto3.client(
                        's3',
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                        region_name=settings.AWS_REGION
                    )
                    s3_key = str(result.file.file_path.name)
                    s3_key = s3_key.replace('\\', '/').strip('/')
                    if s3_key.startswith('https://'):
                        s3_key = s3_key.split('.amazonaws.com/')[-1]
                        s3_key = unquote(s3_key)
                    if not s3_key.startswith('user_files/'):
                        s3_key = f"user_files/{s3_key}"
                    s3_client.delete_object(
                        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                        Key=s3_key
                    )
                except Exception as e:
                    logger.error(f"Error deleting file from S3: {str(e)}", exc_info=True)
            # Delete the file record
            if result.file:
                result.file.delete()

            return Response({'success': True, 'message': 'Scan result rejected and file deleted from S3.'})

        except ServiceScanResult.DoesNotExist:
            logger.error(f"Scan result not found: {scan_id}")
            return Response(
                {'error': 'Scan result not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error rejecting scan: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['GET'])
    def get_scanned_docs(self, request):
        logger.info(f"Getting scanned documents for user {request.user.id}")

        try:
            status = request.query_params.get('status')
            category_id = request.query_params.get('category_id')

            queryset = ServiceScanResult.objects.filter(user=request.user, status='pending')

            if status:
                queryset = queryset.filter(status=status)
            if category_id:
                queryset = queryset.filter(service_category_id=category_id)

            queryset = queryset.order_by('-created_at')

            results = []
            for scan in queryset:
                result = {
                    'id': scan.id,
                    'filename': scan.file.file_name if scan.file else None,
                    'property_id': scan.property_id,
                    'category_id': scan.service_category_id,
                    'provider': scan.provider,
                    'start_date': scan.start_date,
                    'end_date': scan.end_date,
                    'payment_frequency': scan.payment_frequency,
                    'amount': scan.payment_amount,
                    'status': scan.status,
                    'created_at': scan.created_at
                }
                results.append(result)

            return Response({
                'success': True,
                'count': len(results),
                'results': results
            })

        except Exception as e:
            logger.error(f"Error getting scanned documents: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['get'])
    def list_documents(self, request, pk=None):
        """
        List all documents associated with a service
        """
        try:
            service = self.get_object()
            
            # Get all documents associated with this service
            documents = FileSystem.objects.filter(
                object_type='service',
                object_id=service.id,
                user=request.user
            ).order_by('-created_at')
            
            serializer = FileSystemSerializer(documents, many=True, context={'request': request})
            
            return Response({
                'success': True,
                'documents': serializer.data
            })
            
        except Service.DoesNotExist:
            return Response(
                {'error': 'Service not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['show_files'] = True
        return context