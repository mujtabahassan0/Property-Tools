from django.shortcuts import render, get_object_or_404
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from auth_app.authentication import JWTAuthentication
from django.db.models import Case, When, Value, IntegerField
from django.utils import timezone
from datetime import timedelta, datetime
from dateutil.relativedelta import relativedelta
from .models import Insurance, InsuranceScanResult, InsuranceForecast
from .serializers import (
    InsuranceSerializer, 
    InsuranceCreateUpdateSerializer,
    InsuranceScanResultSerializer,
    InsuranceFileSerializer,
    InsuranceForecastCreateSerializer,
    InsuranceForecastSerializer
)
from property.models import Property
from finance.models import FinancialForecast
from filesystem.models import FileSystem
import logging
from rest_framework.parsers import MultiPartParser, FormParser
from django.core.files.storage import default_storage
from django.conf import settings
import os
import mimetypes
from django.utils.text import get_valid_filename
import PyPDF2
import json
from anthropic import Anthropic
from django.http import FileResponse
import requests
from django.http import HttpResponse
from wsgiref.util import FileWrapper
import boto3
from botocore.exceptions import ClientError
from urllib.parse import urlparse
import io
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils.http import urlencode
from botocore.config import Config
from urllib.parse import unquote
import concurrent.futures
from rest_framework.parsers import JSONParser



logger = logging.getLogger(__name__)

class InsuranceViewSet(viewsets.ModelViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    queryset = Insurance.objects.all()
    parser_classes = (MultiPartParser, FormParser, JSONParser)
    
    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return InsuranceCreateUpdateSerializer
        return InsuranceSerializer
    
    def list(self, request, *args, **kwargs):
        try:
            today = timezone.now().date()
            sixty_days = today + timedelta(days=60)
            
            queryset = Insurance.objects.select_related('property').prefetch_related(
                'forecasts', 'document_files'
            ).filter(
                property__user=request.user
            ).annotate(
                priority=Case(
                    When(policy_end_date__range=[today, sixty_days], then=Value(1)),
                    When(policy_end_date__gt=sixty_days, policy_start_date__lte=today, then=Value(2)),
                    When(policy_start_date__gt=today, then=Value(3)),
                    When(policy_end_date__lt=today, then=Value(4)),
                    default=Value(5),
                    output_field=IntegerField(),
                )
            ).order_by('priority', 'policy_start_date')

            serializer = self.get_serializer(queryset, many=True)
            
            return Response({
                "details": {
                    "insurances": serializer.data
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error fetching insurances: {str(e)}")
            return Response({
                "details": f"Error fetching insurances: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def retrieve(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            
            if instance.property.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)
            
            files = FileSystem.objects.filter(
                object_type='insurance',
                object_id=instance.id
            )
            
            forecasts = InsuranceForecast.objects.filter(
                original_insurance=instance
            ).order_by('-created_at')
            
            insurance_data = InsuranceSerializer(instance, context={'request': request}).data
            
            return Response({
                "details": insurance_data,
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error retrieving insurance: {str(e)}")
            return Response({
                "details": f"Error retrieving insurance: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _update_insurance_statuses(self, insurance):
        """Update status of other insurances for the same property"""
        today = timezone.now().date()
        
        # Get all other insurances for the same property
        other_insurances = Insurance.objects.filter(
            property=insurance.property
        ).exclude(id=insurance.id)

        # If this insurance is active, mark others as replaced
        if insurance.policy_start_date <= today <= insurance.policy_end_date:
            other_insurances.update(
                policy_end_date=insurance.policy_start_date - timedelta(days=1)
            )

    def create(self, request, *args, **kwargs):
        logger.info("Starting insurance creation process")
        serializer = self.get_serializer(data=request.data)
        
        if not serializer.is_valid():
            logger.warning(f"Validation errors in insurance creation: {serializer.errors}")
            return Response({
                "details": serializer.errors,
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            logger.info("Creating insurance record")
            insurance = serializer.save()
            logger.info(f"Created insurance record with ID: {insurance.id}")

            # Update status of other insurances
            self._update_insurance_statuses(insurance)

            # Handle file uploads
            files = request.FILES.getlist('document_files')
            for file in files:
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=insurance.property,
                    file_name=file.name,
                    file_type=file.content_type,
                    file_size=file.size,
                    file_path=file,
                    object_type='insurance',
                    object_id=insurance.id,
                    document_subtype='other'
                )
                insurance.document_files.add(file_record)
            insurance.save()

            # Generate financial forecast for the insurance
            try:
                logger.info("Generating financial forecast")
                insurance.generate_financial_forecast()
                logger.info("Completed financial forecast generation")
            except Exception as forecast_error:
                logger.error(f"Error generating financial forecast: {str(forecast_error)}", exc_info=True)

            insurance = Insurance.objects.get(id=insurance.id)
            
            return Response({
                "details": {
                    "message": "Insurance created successfully",
                    "insurance": InsuranceSerializer(insurance).data
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Error creating insurance: {str(e)}", exc_info=True)
            return Response({
                "details": f"Error creating insurance: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        data = request.data.copy()
        
        if instance.property.user != request.user:
            return Response({
                "details": "Permission denied",
                "status": "False"
            }, status=status.HTTP_403_FORBIDDEN)

        property_instance = instance.property
        if 'property_id' in data:
            try:
                property_instance = Property.objects.get(
                    id=data['property_id'],
                    user=request.user
                )
                data['property'] = property_instance.id
            except Property.DoesNotExist:
                return Response({
                    "details": "Property not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

        serializer = self.get_serializer(instance, data=data, partial=kwargs.get('partial', False))
        
        if not serializer.is_valid():
            return Response({
                "details": serializer.errors,
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            files = request.FILES.getlist('documents') or request.FILES.getlist('document_files')
            new_file_ids = []
            for file in files:
                file_type, _ = mimetypes.guess_type(file.name)
                if not file_type:
                    file_type = 'application/octet-stream'
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=property_instance,
                    file_name=file.name,
                    file_type=file_type,
                    file_size=file.size,
                    file_path=file,
                    object_type='insurance',
                    object_id=instance.id,
                    document_subtype='other'
                )
                new_file_ids.append(file_record.id)

            deleted_documents = data.get('deleted_documents', [])
            if isinstance(deleted_documents, str):
                try:
                    deleted_documents = deleted_documents.strip('[]').split(',')
                    deleted_documents = [int(doc_id.strip()) for doc_id in deleted_documents if doc_id.strip()]
                except (ValueError, TypeError):
                    logger.warning(f"Invalid deleted_documents format: {deleted_documents}")
                    deleted_documents = []
            elif isinstance(deleted_documents, (list, tuple)):
                deleted_documents = [int(doc_id) for doc_id in deleted_documents if str(doc_id).isdigit()]
            else:
                deleted_documents = []

            logger.info(f"Processing deletion of documents: {deleted_documents}")
            
            files_to_delete = FileSystem.objects.filter(
                id__in=deleted_documents,
                object_type='insurance',
                object_id=instance.id
            )
            
            for file in files_to_delete:
                try:
                    logger.info(f"Deleting file record: {file.id} - {file.file_name}")
                    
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
                        if file.file_path and os.path.exists(str(file.file_path)):
                            os.remove(str(file.file_path))
                    
                    InsuranceScanResult.objects.filter(file=file).delete()
                    logger.info(f"Deleted related InsuranceScanResult records for file {file.id}")
                    
                    file.delete()
                    logger.info(f"File {file.id} successfully deleted")
                    
                except Exception as e:
                    logger.error(f"Error deleting file {file.id}: {str(e)}", exc_info=True)
                    continue

            FinancialForecast.objects.filter(
                source_type='insurance',
                source_id=instance.id
            ).delete()
            
            if 'deleted_documents' in serializer.validated_data:
                serializer.validated_data.pop('deleted_documents')
                
            insurance = serializer.save()
            
            # Update status of other insurances
            self._update_insurance_statuses(insurance)
            
            if new_file_ids:
                insurance.document_files.add(*new_file_ids)
            
            insurance.refresh_from_db()
            
            try:
                insurance.generate_financial_forecast()
            except Exception as e:
                logger.error(f"Error generating financial forecast: {str(e)}", exc_info=True)
                
            response_data = self.get_serializer(insurance).data
            response_data['documents'] = [
                {
                    'id': f.id,
                    'file_name': f.file_name,
                    'file_type': f.file_type,
                    'file_size': f.file_size,
                    'created_at': f.created_at
                } for f in insurance.document_files.all()
            ]
            
            return Response({
                "details": {
                    "message": "Insurance updated successfully",
                    "insurance": response_data
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error updating insurance: {str(e)}")
            return Response({
                "details": f"Error updating insurance: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            instance.delete()
            return Response({
                "details": "Insurance deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error deleting insurance: {str(e)}")
            return Response({
                "details": f"Error deleting insurance: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'], parser_classes=(MultiPartParser, FormParser))
    def upload_policy_docs(self, request, pk=None):
        try:
            instance = self.get_object()
            
            if not request.user.is_authenticated:
                return Response({
                    "details": "Authentication required",
                    "status": "False"
                }, status=status.HTTP_401_UNAUTHORIZED)

            if instance.property.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            if 'policy_docs' not in request.FILES:
                return Response({
                    "details": "No file provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file = request.FILES['policy_docs']
            if not file:
                return Response({
                    "details": "No selected file",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file_type, _ = mimetypes.guess_type(file.name)
            if not file_type:
                file_type = 'application/octet-stream'

            new_file = FileSystem.objects.create(
                user=request.user,
                property_id=instance.property,
                file_name=file.name,
                file_type=file_type,
                file_size=file.size,
                file_path=file,
                object_type='insurance',
                object_id=instance.id,
                document_subtype='other'
            )

            instance.document_files.add(new_file)
            instance.save()

            file_url = new_file.file_url
            
            return Response({
                "details": {
                    "message": "Policy document uploaded successfully",
                    "files": [{
                        "id": new_file.id,
                        "file_name": new_file.file_name,
                        "file_type": new_file.file_type,
                        "file_size": new_file.file_size,
                        "file_url": file_url,
                        "created_at": new_file.created_at
                    }]
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error uploading policy document: {str(e)}")
            return Response({
                "details": f"Error uploading policy document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['GET'])
    def scan_insurance(self, request):
        try:
            scan_results = InsuranceScanResult.objects.filter(
                user=request.user,
                status='pending'
            ).order_by('-created_at')
            
            properties = Property.objects.filter(user=request.user)

            return Response({
                "details": {
                    "scan_results": InsuranceScanResultSerializer(scan_results, many=True).data,
                    "properties": [{"id": p.id, "address": f"{p.address1}, {p.city}"} for p in properties]
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error fetching scan results: {str(e)}")
            return Response({
                "details": f"Error fetching scan results: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['POST'], parser_classes=(MultiPartParser, FormParser))
    def scan_insurance_docs(self, request):
        try:
            if 'documents' not in request.FILES:
                return Response({
                    "details": "No files provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            files = request.FILES.getlist('documents')

            properties = Property.objects.filter(user=request.user)
            property_list = [{"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"} 
                           for p in properties]

            results = []
            errors = []
            batch_size = 3

            def process_file(file):
                try:
                    text = ""
                    pdf_reader = PyPDF2.PdfReader(file)
                    for page in pdf_reader.pages:
                        text += page.extract_text()

                    client = Anthropic(api_key=settings.ANTHROPIC_API_KEY)
                    message = client.messages.create(
                        model="claude-3-sonnet-20240229",
                        max_tokens=1000,    
                        messages=[{
                            "role": "user",
                            "content": f"""
                            Here are the details of properties:
                            {json.dumps(property_list, indent=2)}

                            Here is the text from an insurance policy document:
                            {text}

                            Please analyze this insurance policy document and return a JSON object with the following fields:
                            - property_id: The ID of the property this policy likely relates to based on address matching
                            - premium: The annual premium amount
                            - start_date: Policy start date in YYYY-MM-DD format
                            - end_date: Policy end date in YYYY-MM-DD format
                            - provider: Insurance provider name

                            If this is not an insurance policy document or you cannot find the required information, return a JSON object with:
                            - error: "This document does not appear to be an insurance policy or required information is missing"

                            Return only the JSON object, no other text.
                            """
                        }]
                    )

                    response_content = message.content[0].text if isinstance(message.content, list) else message.content
                    analysis = json.loads(response_content)

                    if 'error' in analysis:
                        return {'file': file.name, 'error': analysis['error']}

                    if not analysis.get('property_id'):
                        return {'file': file.name, 'error': 'Could not determine which property this insurance policy belongs to'}

                    try:
                        property_instance = Property.objects.get(
                            id=analysis.get('property_id'),
                            user=request.user
                        )
                    except Property.DoesNotExist:
                        return {'file': file.name, 'error': f"Property with ID {analysis.get('property_id')} not found"}

                    file_type, _ = mimetypes.guess_type(file.name)
                    if not file_type:
                        file_type = 'application/octet-stream'

                    file_system = FileSystem.objects.create(
                        user=request.user,
                        property_id=property_instance,
                        file_name=file.name,
                        file_type=file_type,
                        file_size=file.size,
                        file_path=file,  
                        object_type='insurance_scan',
                        object_id=None,
                        document_subtype='other'
                    )

                    scan_result = InsuranceScanResult.objects.create(
                        user=request.user,
                        file=file_system,
                        property=property_instance,
                        premium=analysis.get('premium'),
                        start_date=analysis.get('start_date'),
                        end_date=analysis.get('end_date'),
                        provider=analysis.get('provider')
                    )
                    return scan_result

                except Exception as e:
                    # Delete file from S3 if there's an error
                    if 'file_system' in locals():
                        if hasattr(file_system.file_path, 'storage') and hasattr(file_system.file_path.storage, 'bucket_name'):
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
                    
                    logger.error(f"Error processing file {getattr(file, 'name', 'unknown')}: {str(e)}")
                    return {'file': getattr(file, 'name', 'unknown'), 'error': str(e)}

            # Process files in batches of 3 using threads
            for i in range(0, len(files), batch_size):
                batch = files[i:i+batch_size]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as executor:
                    futures = [executor.submit(process_file, file) for file in batch]
                    for future in concurrent.futures.as_completed(futures):
                        result = future.result()
                        if isinstance(result, InsuranceScanResult):
                            results.append(result)
                        else:
                            # If there's an error, ensure the file is deleted from S3
                            if 'file_system' in locals():
                                if hasattr(file_system.file_path, 'storage') and hasattr(file_system.file_path.storage, 'bucket_name'):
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
                            errors.append(result)

            if not results and errors:
                return Response({
                    "details": {
                        "message": "No valid insurance documents found",
                        "errors": errors
                    },
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            return Response({
                "details": {
                    "message": f"Successfully processed {len(results)} documents",
                    "scan_results": InsuranceScanResultSerializer(results, many=True).data,
                    "errors": errors
                },
                "status": "True" if len(errors) == 0 else "Partial"
            })
        
        except Exception as e:
            logger.error(f"Error scanning insurance documents: {str(e)}")
            return Response({
                "details": f"Error scanning insurance documents: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['POST'], url_path='approve_insurance_scan/(?P<scan_id>[^/.]+)', parser_classes=[JSONParser, MultiPartParser, FormParser])
    def approve_insurance_scan(self, request, scan_id=None):
        try:
            result = InsuranceScanResult.objects.get(id=scan_id)

            if result.user != request.user:
                logger.warning(f"Unauthorized access attempt for scan result {scan_id} by user {request.user.id}")
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            # Use request data if provided, else fallback to scan result
            property_id = request.data.get('property_id') or (result.property.id if result.property else None)
            premium = request.data.get('premium') or result.premium
            start_date = request.data.get('start_date') or result.start_date
            end_date = request.data.get('end_date') or result.end_date
            payment_frequency = request.data.get('payment_frequency') or 'annually'

            # Validate required fields
            missing_fields = []
            if not property_id:
                missing_fields.append('property_id')
            if not premium:
                missing_fields.append('premium')
            if not start_date:
                missing_fields.append('start_date')
            if not end_date:
                missing_fields.append('end_date')
            if not payment_frequency:
                missing_fields.append('payment_frequency')
            if missing_fields:
                return Response({
                    "details": f"Cannot approve scan result. Missing required fields: {', '.join(missing_fields)}",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                property_instance = Property.objects.get(id=property_id, user=request.user)
            except Property.DoesNotExist:
                return Response({
                    "details": "Selected property does not exist or does not belong to you.",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            # Parse dates if needed
            def parse_date_if_str(value):
                if isinstance(value, str):
                    return datetime.strptime(value, "%Y-%m-%d").date()
                return value
            start_date = parse_date_if_str(start_date)
            end_date = parse_date_if_str(end_date)

            insurance = Insurance.objects.create(
                property=property_instance,
                policy_start_date=start_date,
                policy_end_date=end_date,
                premium=premium,
                payment_frequency=payment_frequency
            )

            if result.file:
                # Update the file's object_type and link it to the property to make it visible in documents
                result.file.object_type = 'insurance'
                result.file.object_id = insurance.id
                result.file.property_id = property_instance
                result.file.document_subtype = '-'
                result.file.save()
                insurance.document_files.add(result.file)

            insurance.generate_financial_forecast()

            result.status = 'approved'
            result.save()

            return Response({
                "details": {
                    "message": "Insurance created successfully",
                    "insurance": InsuranceSerializer(insurance).data
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED)

        except InsuranceScanResult.DoesNotExist:
            logger.error(f"Scan result with ID {scan_id} not found")
            return Response({
                "details": "Scan result not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        
        except Exception as e:
            logger.error(f"Error approving insurance scan: {str(e)}")
            return Response({
                "details": f"Error approving insurance scan: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['POST'], url_path='reject_insurance_scan/(?P<scan_id>[^/.]+)')
    def reject_insurance_scan(self, request, scan_id=None):
        try:
            result = InsuranceScanResult.objects.get(id=scan_id)

            if result.user != request.user:
                logger.warning(f"Unauthorized access attempt for scan result {scan_id} by user {request.user.id}")
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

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
                    logger.info(f"Deleting file from S3 - Bucket: {settings.AWS_STORAGE_BUCKET_NAME}, Key: {s3_key}")
                    s3_client.delete_object(
                        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                        Key=s3_key
                    )
                except Exception as e:
                    logger.error(f"Error deleting file from S3: {str(e)}", exc_info=True)
            # Delete the file record
            if result.file:
                result.file.delete()

            return Response({
                "details": "Insurance scan rejected and file deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except InsuranceScanResult.DoesNotExist:
            logger.error(f"Scan result with ID {scan_id} not found")
            return Response({
                "details": "Scan result not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        
        except Exception as e:
            logger.error(f"Error rejecting insurance scan: {str(e)}")
            return Response({
                "details": f"Error rejecting insurance scan: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def view_insurance_doc(self, request, pk=None):
        try:
            file = FileSystem.objects.get(id=pk)
            
            if file.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            file_url = file.file_url
            if not file_url:
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            return Response({
                "details": {
                    "file_url": file_url
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except FileSystem.DoesNotExist:
            return Response({
                "details": "File not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error viewing insurance document: {str(e)}")
            return Response({
                "details": f"Error viewing insurance document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['DELETE'], url_path='delete_policy_doc/(?P<file_id>[^/.]+)')
    def delete_policy_doc(self, request, pk=None, file_id=None):
        try:
            insurance = self.get_object()
            
            if insurance.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            try:
                file = FileSystem.objects.get(id=file_id)
            except FileSystem.DoesNotExist:
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            if file.object_type != 'insurance' or str(file.object_id) != str(pk):
                return Response({
                    "details": "File does not belong to the specified insurance",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            if file.file_path and os.path.exists(str(file.file_path)):
                try:
                    os.remove(str(file.file_path))
                except Exception as e:
                    logger.error(f"Error deleting physical file: {str(e)}")

            file_name = file.file_name
            file.delete()

            return Response({
                "details": f"File '{file_name}' deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error deleting policy document: {str(e)}")
            return Response({
                "details": f"Error deleting file: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'], url_path='download_insurance_doc/(?P<file_id>[^/.]+)')
    def download_insurance_doc(self, request, pk=None, file_id=None):
        try:
            insurance = self.get_object()
            
            if insurance.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            try:
                file = FileSystem.objects.get(
                    id=file_id,
                    object_type='insurance',
                    object_id=pk,
                    user=request.user
                )
            except FileSystem.DoesNotExist:
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            if not file.file_path:
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            try:
                s3_client = boto3.client(
                    's3',
                    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                    config=Config(region_name=settings.AWS_REGION),
                )

                s3_key = str(file.file_path.name)
                s3_key = s3_key.replace('\\', '/').strip('/')
                
                if s3_key.startswith('https://'):
                    s3_key = s3_key.split('.amazonaws.com/')[-1]
                    s3_key = unquote(s3_key)

                if not s3_key.startswith('user_files/'):
                    s3_key = f"user_files/{s3_key}"
                
                logger.info(f"Generating download URL for S3 - Bucket: {settings.AWS_STORAGE_BUCKET_NAME}, Key: {s3_key}")
                
                content_type = mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                
                presigned_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={
                        'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                        'Key': s3_key,
                        'ResponseContentType': content_type,
                        'ResponseContentDisposition': f'attachment; filename="{file.file_name}"'
                    },
                    ExpiresIn=21600  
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

            except s3_client.exceptions.NoSuchKey:
                logger.error(f"File not found in S3 with key: {s3_key}")
                try:
                    prefix = f"user_files/{file.user.id}/{file.object_type}/"
                    response = s3_client.list_objects_v2(
                        Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                        Prefix=prefix
                    )
                    if 'Contents' in response:
                        logger.info(f"Found files with prefix {prefix}:")
                        for obj in response['Contents']:
                            logger.info(f"  - {obj['Key']}")
                except Exception as e:
                    logger.error(f"Error listing S3 objects: {str(e)}")

                return Response({
                    "details": "File not found in storage",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            except Exception as e:
                logger.error(f"Error generating download URL: {str(e)}", exc_info=True)
                return Response({
                    "details": "Error generating download URL",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        except Exception as e:
            logger.error(f"Error in download: {str(e)}")
            return Response({
                "details": f"Error in download: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def check_forecast(self, request, pk=None):
        try:
            insurance = self.get_object()
            
            if insurance.property.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            existing_forecast = InsuranceForecast.objects.filter(
                property=insurance.property,
                is_active=True
            ).first()

            if existing_forecast:
                return Response({
                    "details": {
                        "has_forecast": True,
                        "forecast_id": existing_forecast.id
                    },
                    "status": "True"
                })
            
            return Response({
                "details": {
                    "has_forecast": False
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error checking insurance forecast: {str(e)}")
            return Response({
                "details": f"Error checking insurance forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'])
    def create_forecast(self, request, *args, **kwargs):
        try:
            insurance = self.get_object()  
            
            if not request.user.has_perm('insurance.create_forecast', insurance):
                raise PermissionDenied()

            serializer = InsuranceForecastCreateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            if not serializer.validated_data.get('property'):
                serializer.validated_data['property'] = insurance.property

            if not serializer.validated_data.get('base_annual_premium'):
                serializer.validated_data['base_annual_premium'] = insurance.premium
            if not serializer.validated_data.get('payment_frequency'):
                serializer.validated_data['payment_frequency'] = insurance.payment_frequency

            forecast = serializer.save(original_insurance=insurance)
            
            return Response({
                "details": InsuranceForecastSerializer(forecast).data,
                "status": "True"
            }, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            logger.error(f"Error creating insurance forecast: {str(e)}")
            return Response({
                "details": f"Error creating insurance forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def list_forecasts(self, request, pk=None):
        try:
            insurance = self.get_object()
            
            if insurance.property.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            forecasts = InsuranceForecast.objects.filter(
                property=insurance.property
            ).order_by('-created_at')

            serializer = InsuranceForecastSerializer(forecasts, many=True)
            
            return Response({
                "details": {
                    "forecasts": serializer.data
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error listing insurance forecasts: {str(e)}")
            return Response({
                "details": f"Error listing insurance forecasts: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['DELETE'], url_path='delete_forecast/(?P<forecast_id>[^/.]+)')
    def delete_forecast(self, request, pk=None, forecast_id=None):
        try:
            insurance = self.get_object()
            
            if insurance.property.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            try:
                forecast = InsuranceForecast.objects.get(
                    id=forecast_id,
                    property=insurance.property
                )
            except InsuranceForecast.DoesNotExist:
                return Response({
                    "details": "Forecast not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            forecast.delete()

            return Response({
                "details": "Forecast deleted successfully",
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error deleting insurance forecast: {str(e)}")
            return Response({
                "details": f"Error deleting insurance forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)