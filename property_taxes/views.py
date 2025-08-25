import os
import json
import logging
from datetime import datetime
from django.conf import settings
from django.shortcuts import get_object_or_404, render, redirect
from django.http import FileResponse, HttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from rest_framework import viewsets, status, parsers
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from anthropic import Anthropic
import PyPDF2
import mimetypes
from django.db.models import Q
import boto3
from botocore.config import Config
from dateutil.relativedelta import relativedelta
from django.db import transaction
import re
from io import BytesIO
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

import os
import json
import logging
import mimetypes
from datetime import datetime

import pytesseract
import pdf2image

from django.conf import settings
from rest_framework import status, parsers
from rest_framework.decorators import action
from rest_framework.response import Response

from forecast.models import Forecast
from .models import (
    PropertyTax, 
    PropertyTaxScanResult, 
    PropertyTaxForecast, 
    PropertyTaxForecastPeriod
)
from .serializers import (
    PropertyTaxSerializer, 
    PropertyTaxScanResultSerializer, 
    PropertyTaxForecastSerializer,
    PropertyTaxForecastCreateSerializer,
    PropertyTaxForecastPeriodSerializer,
    ForecastSerializer
)
from property.models import Property
from finance.models import FinancialForecast, Account, AccountRole
from filesystem.models import FileSystem

logger = logging.getLogger('property_taxes')
logger.setLevel(logging.INFO)

ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY')
if ANTHROPIC_API_KEY:
    anthropic = Anthropic(api_key=ANTHROPIC_API_KEY)
else:
    anthropic = None
    logger.warning("ANTHROPIC_API_KEY not set - AI features will be disabled")

def allowed_file(filename):
    ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif'}
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

class ForecastViewSet(viewsets.ModelViewSet):
    serializer_class = ForecastSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return Forecast.objects.filter(
            user=self.request.user,
            forecast_type='property_tax'
        )
    
    def perform_create(self, serializer):
        serializer.save(
            user=self.request.user,
            forecast_type='property_tax'
        )


class PropertyTaxViewSet(viewsets.ModelViewSet):
    serializer_class = PropertyTaxSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        try:
            logger.info(f"PropertyTaxViewSet.get_queryset - User ID: {self.request.user.id}")
            
            queryset = PropertyTax.objects.filter(
                Q(property_id__user=self.request.user) | 
                Q(property_id__in=Property.objects.filter(user=self.request.user))
            )
            
            logger.info(f"PropertyTaxViewSet.get_queryset - Query: {queryset.query}")
            
            list(queryset)
            logger.info(f"PropertyTaxViewSet.get_queryset - Successfully executed query")
            return queryset
        except Exception as e:
            logger.error(f"PropertyTaxViewSet.get_queryset - Error: {str(e)}", exc_info=True)
            logger.error(f"PropertyTaxViewSet.get_queryset - Error type: {type(e).__name__}")
            logger.error(f"PropertyTaxViewSet.get_queryset - Error args: {e.args}")
            raise
    
    def create(self, request, *args, **kwargs):
        files = request.FILES.getlist('documents')
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        property_tax = serializer.save()

        # Mark previous expired property taxes for this property and assessment year as 'replaced'
        PropertyTax.objects.filter(
            property_id=property_tax.property_id,
            assessment_year=property_tax.assessment_year,
            due_date__lt=property_tax.due_date,
            _status='expired'
        ).update(_status='replaced')

        file_ids = []
        for file in files:
            file_type, _ = mimetypes.guess_type(file.name)
            if not file_type:
                file_type = 'application/octet-stream'
            file_record = FileSystem.objects.create(
                user=request.user,
                property_id=property_tax.property_id,
                file_name=file.name,
                file_type=file_type,
                file_size=file.size,
                file_path=file,
                object_type='property_tax',
                object_id=property_tax.id,
                document_subtype='other'
            )
            file_ids.append(file_record.id)
        if file_ids:
            property_tax.document_files.set(file_ids)
        try:
            property_tax.generate_financial_forecast()
        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}", exc_info=True)
        headers = self.get_success_headers(serializer.data)
        # Add files to response
        response_data = self.get_serializer(property_tax).data
        response_data['documents'] = [
            {
                'id': f.id,
                'file_name': f.file_name,
                'file_type': f.file_type,
                'file_size': f.file_size,
                'file_url': f.file_url,
                'created_at': f.created_at
            } for f in property_tax.document_files.all()
        ]
        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)
    
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()

        # Handle new file uploads
        files = request.FILES.getlist('documents') or request.FILES.getlist('document_files')
        new_file_ids = []
        for file in files:
            file_type, _ = mimetypes.guess_type(file.name)
            if not file_type:
                file_type = 'application/octet-stream'
            file_record = FileSystem.objects.create(
                user=request.user,
                property_id=instance.property_id,
                file_name=file.name,
                file_type=file_type,
                file_size=file.size,
                file_path=file,
                object_type='property_tax',
                object_id=instance.id,
                document_subtype='other'
            )
            new_file_ids.append(file_record.id)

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
                object_type='property_tax',
                object_id=instance.id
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
                    PropertyTaxScanResult.objects.filter(file=file).delete()
                    logger.info(f"Deleted related PropertyTaxScanResult records for file {file.id}")
                    
                    # Delete the file record
                    file.delete()
                    logger.info(f"File {file.id} successfully deleted")
                    
                except Exception as e:
                    logger.error(f"Error deleting file {file.id}: {str(e)}", exc_info=True)
                    continue
                    
        except Exception as e:
            logger.error(f"Error processing deleted_documents: {str(e)}", exc_info=True)

        # Update the instance with new data
        FinancialForecast.objects.filter(
            source_type='property_tax',
            source_id=instance.id
        ).delete()
        
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        
        # Remove deleted_documents from validated_data if present
        if 'deleted_documents' in serializer.validated_data:
            serializer.validated_data.pop('deleted_documents')
            
        property_tax = serializer.save()
        
        # Add new files to the ManyToMany field (append, don't overwrite)
        if new_file_ids:
            property_tax.document_files.add(*new_file_ids)
        
        try:
            property_tax.generate_financial_forecast()
        except Exception as e:
            logger.error(f"Error generating financial forecast: {str(e)}", exc_info=True)
            
        # Add files to response
        response_data = self.get_serializer(property_tax).data
        response_data['documents'] = [
            {
                'id': f.id,
                'file_name': f.file_name,
                'file_type': f.file_type,
                'file_size': f.file_size,
                'file_url': f.file_url if hasattr(f, 'file_url') else None,
                'created_at': f.created_at
            } for f in property_tax.document_files.all()
        ]
        return Response(response_data)
    
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            instance.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            logger.error(f"Error deleting property tax: {str(e)}", exc_info=True)
            return Response({
                'status': 'error',
                'message': str(e),
                'code': 500
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=True, methods=['post'], parser_classes=[parsers.MultiPartParser, parsers.FormParser])
    def upload_documents(self, request, pk=None):
        try:
            property_tax = self.get_object()
            
            if not request.user.is_authenticated:
                return Response({
                    "details": "Authentication required",
                    "status": "False"
                }, status=status.HTTP_401_UNAUTHORIZED)

            if property_tax.property_id.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            if 'documents' not in request.FILES:
                return Response({
                    "details": "No files provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            files = request.FILES.getlist('documents')
            uploaded_files = []

            for file in files:
                if not file:
                    continue

                file_type, _ = mimetypes.guess_type(file.name)
                if not file_type:
                    file_type = 'application/octet-stream'

                # Save file using Django's storage
                file_content = file.read()
                file_name = file.name
                content_file = ContentFile(file_content, name=file_name)

                # Create file record (file_path as ContentFile, file_size as len(file_content))
                file_system = FileSystem.objects.create(
                    user=request.user,
                    file_name=file_name,
                    file_type=file_type,
                    file_size=len(file_content),
                    file_path=content_file,
                    object_type='property_tax'
                )
                logger.debug(f"Saved file to {file_system.file_path}")

                # Link the uploaded file to the property tax record
                property_tax.document_files.add(file_system)

                # Get the S3 URL for the uploaded file
                file_url = file_system.file_url
                
                uploaded_files.append({
                    "id": file_system.id,
                    "file_name": file_system.file_name,
                    "file_type": file_system.file_type,
                    "file_size": file_system.file_size,
                    "file_url": file_url,
                    "created_at": file_system.created_at
                })

            return Response({
                "details": {
                    "message": "Documents uploaded successfully",
                    "files": uploaded_files
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error uploading documents: {str(e)}", exc_info=True)
            return Response({
                "details": f"Error uploading documents: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=False, methods=['get'])
    def get_properties(self, request):
        try:
            properties = Property.objects.filter(owner=request.user)
            property_list = [
                {"id": p.id, "name": f"{p.address1}, {p.city}"} 
                for p in properties
            ]
            return Response(property_list)
        except Exception as e:
            logger.error(f"Error getting properties: {str(e)}", exc_info=True)
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=True, methods=['get'])
    def documents(self, request, pk=None):
        try:
            property_tax = self.get_object()
            files = FileSystem.objects.filter(
                object_type='property_tax',
                object_id=property_tax.id
            )
            serializer = PropertyTaxDocumentSerializer(files, many=True)
            return Response(serializer.data)
        except Exception as e:
            logger.error(f"Error getting documents: {str(e)}", exc_info=True)
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def check_forecast(self, request, pk=None):
        try:
            property_tax = self.get_object()
            
            if property_tax.property_id.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            existing_forecast = PropertyTaxForecast.objects.filter(
                property_id=property_tax.property_id,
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
            logger.error(f"Error checking property tax forecast: {str(e)}")
            return Response({
                "details": f"Error checking property tax forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'])
    def create_forecast(self, request, pk=None):
        try:
            property_tax = self.get_object()
            
            if property_tax.property_id.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            # Use the new serializer
            serializer = PropertyTaxForecastCreateSerializer(
                data={
                    **request.data,
                    'property_id': property_tax.property_id.id,
                    'base_annual_tax': property_tax.amount,
                    'name': request.data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
                    'start_date': request.data.get('start_date', datetime.now().date()),
                    'end_date': request.data.get('end_date', (datetime.now() + relativedelta(years=3)).date())
                },
                context={'request': request}
            )
            
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)
                
            try:
                with transaction.atomic():
                    forecast = serializer.save(original_property_tax=property_tax)
                    
                    return Response({
                        "details": {
                            "message": "Property tax forecast created successfully",
                            "forecast": PropertyTaxForecastSerializer(forecast).data
                        },
                        "status": "True"
                    }, status=status.HTTP_201_CREATED)
                    
            except Exception as e:
                logger.error(f"Error creating forecast: {str(e)}")
                return Response({
                    "details": f"Error creating forecast: {str(e)}",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        except Exception as e:
            logger.error(f"Error creating property tax forecast: {str(e)}")
            return Response({
                "details": f"Error creating property tax forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def list_forecasts(self, request, pk=None):
        try:
            property_tax = self.get_object()
            
            if property_tax.property_id.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            forecasts = PropertyTaxForecast.objects.filter(
                property_id=property_tax.property_id
            ).order_by('-created_at')

            serializer = PropertyTaxForecastSerializer(forecasts, many=True)
            
            return Response({
                "details": {
                    "forecasts": serializer.data
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error listing property tax forecasts: {str(e)}")
            return Response({
                "details": f"Error listing property tax forecasts: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['DELETE'], url_path='delete_forecast/(?P<forecast_id>[^/.]+)')
    def delete_forecast(self, request, pk=None, forecast_id=None):
        try:
            property_tax = self.get_object()
            
            if property_tax.property_id.user != request.user:
                return Response({
                    "details": "Permission denied",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            try:
                forecast = PropertyTaxForecast.objects.filter(
                    id=forecast_id,
                    property_id=property_tax.property_id
                ).first()
                if not forecast:
                    return Response({
                        "details": "Forecast not found",
                        "status": "False"
                    }, status=status.HTTP_404_NOT_FOUND)
            except PropertyTaxForecast.DoesNotExist:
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
            logger.error(f"Error deleting property tax forecast: {str(e)}")
            return Response({
                "details": f"Error deleting property tax forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PropertyTaxScanResultViewSet(viewsets.ModelViewSet):
    serializer_class = PropertyTaxScanResultSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        status_filter = self.request.query_params.get('status', None)
        queryset = PropertyTaxScanResult.objects.filter(user=self.request.user, status='pending')
        
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        else:
            queryset = queryset.exclude(status='rejected')
        
        return queryset
    
    @action(detail=False, methods=['post'], parser_classes=[parsers.MultiPartParser, parsers.FormParser], url_path='scan-documents')
    def scan_documents(self, request):
        import concurrent.futures
        logger.info("Starting property tax document scan process")
        if 'documents' not in request.FILES:
            logger.warning("No files provided in request")
            return Response({'status': 'error', 'message': 'No files provided', 'code': 400}, status=status.HTTP_400_BAD_REQUEST)

        files = request.FILES.getlist('documents')
        logger.info(f"Processing {len(files)} documents")

        properties = Property.objects.filter(user=request.user)
        property_list = [{"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"} for p in properties]
        logger.info(f"Found {len(properties)} properties for matching")

        results = []
        errors = []
        batch_size = 3

        def process_file(file):
            try:
                if not allowed_file(file.name):
                    return {'file': getattr(file, 'name', 'unknown'), 'error': f'File type not allowed: {file.name}'}

                # Read file content first
                file_content = file.read()
                file_name = file.name
                file_type, _ = mimetypes.guess_type(file_name)
                if not file_type:
                    file_type = 'application/octet-stream'

                # Validate PDF content before saving
                try:
                    pdf_buffer = BytesIO(file_content)
                    pdf_reader = PyPDF2.PdfReader(pdf_buffer)
                    if not pdf_reader.pages:
                        return {'file': file_name, 'error': 'PDF file is empty or corrupted'}
                    
                    # Extract text to validate content
                    text = ""
                    for page in pdf_reader.pages:
                        text += page.extract_text()
                    if not text.strip():
                        return {'file': file_name, 'error': 'PDF file contains no extractable text'}
                except Exception as e:
                    return {'file': file_name, 'error': f'Invalid PDF file: {str(e)}'}

                # Only create FileSystem instance if PDF is valid
                file_system = FileSystem(
                    user=request.user,
                    file_name=file_name,
                    file_type=file_type,
                    file_size=len(file_content),
                    object_type='property_tax_scan'
                )
                # Save file to S3 using FileField's .save()
                file_system.file_path.save(file_name, ContentFile(file_content))
                file_system.save()
                logger.debug(f"Saved file to {file_system.file_path}")

                # Prepare prompt for Claude
                prompt = f"""You are a precise document parser. Analyze this property tax document and extract the exact information in JSON format.\n\nAvailable properties for matching:\n{json.dumps(property_list, indent=2)}\n\nTask: Extract these exact fields from the document:\n1. Property Address: Find and match with provided property list\n2. Total Amount Due: Look for exact dollar amount after \"Total Due\", \"Amount Due\", or \"Balance Due\"\n3. Assessment Year: Find the tax year or assessment year\n4. Due Date: Find the payment deadline or delinquent date\n\nDocument text to analyze:\n{text}\n\nRespond with ONLY a JSON array like this:\n[\n    {{\n        \"property_id\": (number - matching ID from property list),\n        \"assessment_year\": (number - exact year from document),\n        \"amount\": (number - exact amount without $ symbol),\n        \"due_date\": (string - \"YYYY-MM-DD\" format)\n    }}\n]\n\nRules:\n- Extract EXACT values from the document\n- Do not make assumptions\n- Include only properties that match the provided list\n- Return ONLY the JSON array, no other text"""

                logger.debug(f"Sending prompt to Claude: {prompt[:1000]}")

                message = anthropic.messages.create(
                    model="claude-3-sonnet-20240229",
                    max_tokens=1000,
                    temperature=0,
                    messages=[{
                        "role": "user",
                        "content": prompt
                    }]
                )
                logger.info("Received response from Claude")

                # Process Claude's response
                response_content = message.content[0].text if isinstance(message.content, list) else message.content
                logger.info(f"Raw Claude response: {response_content}")

                try:
                    # Validate and parse JSON response
                    assessments = json.loads(response_content)
                    logger.info(f"Parsed assessments: {json.dumps(assessments, indent=2)}")

                    if not assessments:
                        # Clean up file if no assessments found
                        if default_storage.exists(file_system.file_path.name):
                            default_storage.delete(file_system.file_path.name)
                        file_system.delete()
                        return {'file': file_name, 'error': 'No tax assessments found in document'}

                    # Create scan results for each assessment
                    scan_results = []
                    for assessment in assessments:
                        logger.info(f"Creating scan result for assessment: {assessment}")
                        scan_result = PropertyTaxScanResult.objects.create(
                            user=request.user,
                            file=file_system,
                            property_id=Property.objects.get(id=assessment.get('property_id')),
                            assessment_year=assessment.get('assessment_year'),
                            amount=assessment.get('amount'),
                            due_date=datetime.strptime(assessment.get('due_date'), '%Y-%m-%d').date()
                        )
                        scan_results.append(scan_result)
                        logger.info(f"Created scan result for property_id: {assessment.get('property_id')}")
                    return scan_results

                except json.JSONDecodeError as e:
                    logger.error(f"Failed to parse Claude's response as JSON: {str(e)}")
                    logger.error(f"Invalid JSON content: {response_content}")
                    # Clean up file if parse fails
                    if default_storage.exists(file_system.file_path.name):
                        default_storage.delete(file_system.file_path.name)
                    file_system.delete()
                    return {'file': file_name, 'error': f'Failed to parse scan results: {str(e)}'}
                except Exception as e:
                    logger.error(f"Error in assessment processing: {str(e)}")
                    if default_storage.exists(file_system.file_path.name):
                        default_storage.delete(file_system.file_path.name)
                    file_system.delete()
                    return {'file': file_name, 'error': str(e)}
            except Exception as e:
                logger.error(f"Error processing file {getattr(file, 'name', 'unknown')}: {str(e)}", exc_info=True)
                return {'file': getattr(file, 'name', 'unknown'), 'error': str(e)}

        # Process files in batches of 3 using threads
        for i in range(0, len(files), batch_size):
            batch = files[i:i+batch_size]
            with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as executor:
                futures = [executor.submit(process_file, file) for file in batch]
                for future in concurrent.futures.as_completed(futures):
                    result = future.result()
                    if isinstance(result, list):
                        results.extend(result)
                    elif isinstance(result, PropertyTaxScanResult):
                        results.append(result)
                    else:
                        errors.append(result)

        if not results:
            return Response({'status': 'warning', 'message': 'No property tax assessments found in the uploaded documents', 'errors': errors, 'code': 400}, status=status.HTTP_400_BAD_REQUEST)

        serializer = PropertyTaxScanResultSerializer(results, many=True)
        return Response({'status': 'success' if not errors else 'Partial', 'message': f'Successfully processed {len(results)} tax assessments', 'data': serializer.data, 'errors': errors, 'code': 201}, status=status.HTTP_201_CREATED)
    
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        scan_result = self.get_object()
        if scan_result.user != request.user:
            return Response({'error': 'Unauthorized'}, status=status.HTTP_403_FORBIDDEN)
        try:
            # Use request data if provided, else fallback to scan result
            property_id = request.data.get('property_id') or (scan_result.property_id.id if scan_result.property_id else None)
            amount = request.data.get('amount') or scan_result.amount
            due_date = request.data.get('due_date') or scan_result.due_date
            assessment_year = request.data.get('assessment_year') or scan_result.assessment_year
            status_value = request.data.get('status') or 'active'

            # Validate required fields
            missing_fields = []
            if not property_id:
                missing_fields.append('property_id')
            if not amount:
                missing_fields.append('amount')
            if not due_date:
                missing_fields.append('due_date')
            if not assessment_year:
                missing_fields.append('assessment_year')
            if missing_fields:
                return Response({
                    'success': False,
                    'error': f'Cannot approve scan result. Missing required fields: {", ".join(missing_fields)}'
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                property_instance = Property.objects.get(id=property_id, user=request.user)
            except Property.DoesNotExist:
                return Response({
                    'success': False,
                    'error': 'Selected property does not exist or does not belong to you.'
                }, status=status.HTTP_400_BAD_REQUEST)

            # Parse due_date if needed
            from datetime import datetime
            def parse_date_if_str(value):
                if isinstance(value, str):
                    return datetime.strptime(value, "%Y-%m-%d").date()
                return value
            due_date = parse_date_if_str(due_date)

            with transaction.atomic():
                # Create new PropertyTax record
                property_tax = PropertyTax.objects.create(
                    property_id=property_instance,
                    amount=amount,
                    due_date=due_date,
                    assessment_year=assessment_year,
                    status=status_value
                )
                # Mark previous expired property taxes for this property and assessment year as 'replaced'
                PropertyTax.objects.filter(
                    property_id=property_tax.property_id,
                    assessment_year=property_tax.assessment_year,
                    due_date__lt=property_tax.due_date,
                    _status='expired'
                ).update(_status='replaced')
                # Add the document file to the property tax record
                if scan_result.file:
                    scan_result.file.object_type = 'property_tax'
                    scan_result.file.object_id = property_tax.id
                    scan_result.file.property_id = property_instance
                    scan_result.file.document_subtype = '-'
                    scan_result.file.save()
                    property_tax.document_files.add(scan_result.file)
                # Update scan result status
                scan_result.status = 'approved'
                scan_result.save()
                # Generate financial forecast for the new property tax
                try:
                    property_tax.generate_financial_forecast()
                except Exception as e:
                    logger.error(f"Error generating financial forecast: {str(e)}", exc_info=True)
                return Response({
                    'success': True,
                    'message': 'Scan result approved and property tax record created successfully',
                    'scan_result_id': scan_result.id,
                    'property_tax_id': property_tax.id,
                    'status': scan_result.status
                })
        except Exception as e:
            logger.error(f"Error approving scan result: {str(e)}", exc_info=True)
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        scan_result = self.get_object()
        
        if scan_result.user != request.user:
            return Response({'error': 'Unauthorized'}, status=status.HTTP_403_FORBIDDEN)
        
        # Set status to rejected first
        scan_result.status = 'rejected'
        scan_result.save()

        # Delete file from S3 if it exists
        if scan_result.file and scan_result.file.file_path:
            try:
                s3_client = boto3.client(
                    's3',
                    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                    region_name=settings.AWS_REGION
                )
                s3_key = str(scan_result.file.file_path.name)
                s3_key = s3_key.replace('\\', '/').strip('/')
                from urllib.parse import unquote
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
        if scan_result.file:
            scan_result.file.delete()
        return Response({'success': True, 'message': 'Scan result rejected and file deleted from S3.'})

    def _add_cors_headers(self, response):
        response["Access-Control-Allow-Origin"] = "https://staging.propertytools.ai"
        response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        response["Access-Control-Allow-Credentials"] = "true"
        return response


class PropertyTaxForecastViewSet(viewsets.ModelViewSet):
    serializer_class = PropertyTaxForecastSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        property_id = self.request.query_params.get('property_id', None)
        queryset = PropertyTaxForecast.objects.filter(property__user=self.request.user)
        
        if property_id:
            queryset = queryset.filter(property_id=property_id)
            
        return queryset
    
    def perform_create(self, serializer):
        forecast = serializer.save()
        forecast.generate_financial_forecast()
    
    def perform_update(self, serializer):
        forecast = serializer.save()
        
        FinancialForecast.objects.filter(
            source_type='property_tax_forecast',
            source_id=forecast.id,
            is_forecast=True
        ).delete()
        
        forecast.generate_financial_forecast()


class PropertyTaxForecastPeriodViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PropertyTaxForecastPeriodSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        forecast_id = self.request.query_params.get('forecast_id', None)
        queryset = PropertyTaxForecastPeriod.objects.filter(
            forecast__property__user=self.request.user
        )
        
        if forecast_id:
            queryset = queryset.filter(forecast_id=forecast_id)
            
        return queryset


class FileViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    
    @action(detail=True, methods=['get'])
    def view(self, request, pk=None):
        logger.info(f"Starting document view for file ID: {pk}")
        logger.info(f"Request user: {request.user.id}")

        try:
            file = FileSystem.objects.get(id=pk)
            logger.info(f"Found file record: {file.id}")

            if file.user != request.user:
                logger.error(f"User {request.user.id} not authorized to view file {pk}")
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            # Check if using S3 storage
            if hasattr(file.file_path, 'storage') and hasattr(file.file_path.storage, 'bucket_name'):
                try:
                    # Initialize S3 client
                    s3_client = boto3.client(
                        's3',
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                        region_name=settings.AWS_REGION
                    )

                    # Get the S3 key (relative path in the bucket)
                    s3_key = file.file_path.name
                    logger.info(f"Generating view URL for S3 - Bucket: {settings.AWS_STORAGE_BUCKET_NAME}, Key: {s3_key}")

                    # Generate presigned URL with inline content disposition
                    url = s3_client.generate_presigned_url(
                        'get_object',
                        Params={
                            'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                            'Key': s3_key,
                            'ResponseContentType': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream',
                            'ResponseContentDisposition': f'inline; filename="{file.file_name}"'
                        },
                        ExpiresIn=21600  # URL expires in 1 hour
                    )

                    return Response({
                        'url': url,
                        'file_name': file.file_name,
                        'content_type': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    })

                except Exception as e:
                    logger.error(f"Error generating view URL: {str(e)}", exc_info=True)
                    return Response(
                        {'error': f'Error generating view URL: {str(e)}'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )
            else:
                # Handle local file storage
                if not file.file_path:
                    logger.error("File path is empty")
                    return Response(
                        {'error': 'File not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )

                try:
                    # Get the actual file path
                    file_path = file.file_path.path
                    
                    if not os.path.exists(file_path):
                        logger.error(f"File does not exist at path: {file_path}")
                        return Response(
                            {'error': 'File not found on disk'},
                            status=status.HTTP_404_NOT_FOUND
                        )

                    # For local files, we'll still use direct streaming since we don't have S3
                    content_type = mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    response = FileResponse(
                        open(file_path, 'rb'),
                        content_type=content_type,
                        as_attachment=False,
                        filename=file.file_name
                    )

                    # Add CORS headers
                    response["Access-Control-Allow-Origin"] = "*"
                    response["Access-Control-Allow-Methods"] = "GET, OPTIONS"
                    response["Access-Control-Allow-Headers"] = "Content-Type, Authorization"

                    return response

                except Exception as e:
                    logger.error(f"Error serving local file: {str(e)}", exc_info=True)
                    return Response(
                        {'error': f'Error accessing file: {str(e)}'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

        except FileSystem.DoesNotExist:
            logger.error(f"File with ID {pk} not found")
            return Response(
                {'error': 'File not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error in view: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        logger.info(f"Starting document download for file ID: {pk}")
        logger.info(f"Request user: {request.user.id}")

        try:
            file = FileSystem.objects.get(id=pk)
            logger.info(f"Found file record: {file.id}")

            if file.user != request.user:
                logger.error(f"User {request.user.id} not authorized to download file {pk}")
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            # Check if using S3 storage
            if hasattr(file.file_path, 'storage') and hasattr(file.file_path.storage, 'bucket_name'):
                try:
                    # Initialize S3 client
                    s3_client = boto3.client(
                        's3',
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                        region_name=settings.AWS_REGION
                    )

                    # Get the S3 key (relative path in the bucket)
                    s3_key = file.file_path.name
                    logger.info(f"Generating download URL for S3 - Bucket: {settings.AWS_STORAGE_BUCKET_NAME}, Key: {s3_key}")

                    # Generate presigned URL with attachment content disposition for download
                    url = s3_client.generate_presigned_url(
                        'get_object',
                        Params={
                            'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                            'Key': s3_key,
                            'ResponseContentType': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream',
                            'ResponseContentDisposition': f'attachment; filename="{file.file_name}"'
                        },
                        ExpiresIn=21600  # URL expires in 1 hour
                    )

                    return Response({
                        'url': url,
                        'file_name': file.file_name,
                        'content_type': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    })

                except Exception as e:
                    logger.error(f"Error generating download URL: {str(e)}", exc_info=True)
                    return Response(
                        {'error': f'Error generating download URL: {str(e)}'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )
            else:
                # Handle local file storage
                if not file.file_path:
                    logger.error("File path is empty")
                    return Response(
                        {'error': 'File not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )

                try:
                    # Get the actual file path
                    file_path = file.file_path.path
                    
                    if not os.path.exists(file_path):
                        logger.error(f"File does not exist at path: {file_path}")
                        return Response(
                            {'error': 'File not found on disk'},
                            status=status.HTTP_404_NOT_FOUND
                        )

                    # For local files, we'll still use direct streaming since we don't have S3
                    content_type = mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    response = FileResponse(
                        open(file_path, 'rb'),
                        content_type=content_type,
                        as_attachment=True,
                        filename=file.file_name
                    )

                    # Add CORS headers
                    response["Access-Control-Allow-Origin"] = "*"
                    response["Access-Control-Allow-Methods"] = "GET, OPTIONS"
                    response["Access-Control-Allow-Headers"] = "Content-Type, Authorization"

                    return response

                except Exception as e:
                    logger.error(f"Error serving local file: {str(e)}", exc_info=True)
                    return Response(
                        {'error': f'Error downloading file: {str(e)}'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

        except FileSystem.DoesNotExist:
            logger.error(f"File with ID {pk} not found")
            return Response(
                {'error': 'File not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error in download: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=True, methods=['delete'])
    def delete(self, request, pk=None):
        file = get_object_or_404(FileSystem, pk=pk)
        
        if file.user != request.user:
            return Response({'error': 'Unauthorized'}, status=status.HTTP_403_FORBIDDEN)
            
        try:
            other_files = FileSystem.objects.filter(
                file_path=file.file_path,
                object_type='property_tax'
            ).exclude(id=file.id).count()

            if other_files == 0 and file.file_path and os.path.exists(str(file.file_path)):
                try:
                    os.remove(str(file.file_path))
                except Exception as e:
                    logger.error(f"Error deleting file {file.file_path}: {str(e)}")

            file.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)