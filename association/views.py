from django.shortcuts import render
from rest_framework import viewsets, status, permissions, parsers
from rest_framework.decorators import action
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError
from django.http import FileResponse
from django.conf import settings
from django.utils import timezone
import os
import mimetypes
from .models import AssociationFee, AssociationPayment, AssociationScanResult
from .serializers import (
    AssociationFeeSerializer,
    AssociationPaymentSerializer,
    AssociationScanResultSerializer,
    FileSystemSerializer
)
from property.models import Property
from filesystem.models import FileSystem
import logging
from anthropic import Anthropic
import json
import PyPDF2
from datetime import datetime
from rest_framework.permissions import IsAuthenticated
from services.serializers import ServiceScanResultSerializer
from services.views import anthropic_client
from django.core.files.storage import default_storage
import requests
from urllib.parse import unquote
import boto3
from botocore.config import Config
from rest_framework.parsers import MultiPartParser, FormParser
import concurrent.futures

logger = logging.getLogger(__name__)

class AssociationFeeViewSet(viewsets.ModelViewSet):
    serializer_class = AssociationFeeSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser)

    def get_queryset(self):
        return AssociationFee.objects.filter(property__user=self.request.user)

    def create(self, request, *args, **kwargs):
        try:
            files = request.FILES.getlist('document_files')
            data = request.data.copy()
            data['property_id'] = data.get('property_id')

            serializer = self.get_serializer(data=data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            association_fee = serializer.save()

            # Handle file uploads
            for file in files:
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=association_fee.property,
                    file_name=file.name,
                    file_type=file.content_type,
                    file_size=file.size,
                    file_path=file,
                    object_type='association_fee',
                    object_id=association_fee.id,
                    document_subtype='other'
                )
                association_fee.document_files.add(file_record)

            # Mark previous expired fees for this property as 'replaced'
            AssociationFee.objects.filter(
                property=association_fee.property,
                status='expired'
            ).update(status='replaced')

            association_fee.save()
            # Create actual financial entries for dashboard
            association_fee.create_actual_financial_entries()
            return Response(self.get_serializer(association_fee).data, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error(f"Error creating association fee: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            data = request.data.copy()

            # Handle new file uploads
            files = request.FILES.getlist('documents') or request.FILES.getlist('document_files')
            new_file_ids = []
            for file in files:
                file_type, _ = mimetypes.guess_type(file.name)
                if not file_type:
                    file_type = 'application/octet-stream'
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=instance.property,
                    file_name=file.name,
                    file_type=file_type,
                    file_size=file.size,
                    file_path=file,
                    object_type='association_fee',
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
                    object_type='association_fee',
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
                        AssociationScanResult.objects.filter(file=file).delete()
                        logger.info(f"Deleted related AssociationScanResult records for file {file.id}")
                        
                        # Delete the file record
                        file.delete()
                        logger.info(f"File {file.id} successfully deleted")
                        
                    except Exception as e:
                        logger.error(f"Error deleting file {file.id}: {str(e)}", exc_info=True)
                        continue
                        
            except Exception as e:
                logger.error(f"Error processing deleted_documents: {str(e)}", exc_info=True)

            # Update the instance with new data
            serializer = self.get_serializer(instance, data=data, partial=True, context={'request': request})
            serializer.is_valid(raise_exception=True)
            
            # Remove deleted_documents from validated_data if present
            if 'deleted_documents' in serializer.validated_data:
                serializer.validated_data.pop('deleted_documents')
                
            association_fee = serializer.save()
            
            # Add new files to the ManyToMany field (append, don't overwrite)
            if new_file_ids:
                association_fee.document_files.add(*new_file_ids)

            # Get serialized data
            response_data = self.get_serializer(association_fee).data
            
            # Replace document_files with documents in response
            if 'document_files' in response_data:
                response_data['documents'] = [
                    {
                        'id': f.id,
                        'file_name': f.file_name,
                        'file_type': f.file_type,
                        'file_size': f.file_size,
                        'file_url': f.file_url if hasattr(f, 'file_url') else None,
                        'created_at': f.created_at
                    } for f in association_fee.document_files.all()
                ]
                del response_data['document_files']

            # Create actual financial entries for dashboard
            association_fee.create_actual_financial_entries()

            return Response(response_data)
        except Exception as e:
            logger.error(f"Error updating association fee: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['post'])
    def upload_documents(self, request, pk=None):
        fee = self.get_object()
        if 'association_docs' not in request.FILES:
            return Response(
                {'error': 'No file part'},
                status=status.HTTP_400_BAD_REQUEST
            )

        files = request.FILES.getlist('association_docs')
        if not files:
            return Response(
                {'error': 'No selected file'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            uploaded_files = []
            for file in files:
                if file and self._allowed_file(file.name):
                    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
                    filename = f"{timestamp}_{file.name}"
                    
                    file_record = FileSystem.objects.create(
                        user=request.user,
                        property_id=fee.property,
                        file_name=file.name,
                        file_type=file.content_type,
                        file_size=file.size,
                        file_path=file,
                        object_type='association_fee',
                        object_id=fee.id,
                        document_subtype='other'
                    )
                    
                    fee.document_files.add(file_record)
                    uploaded_files.append(file_record)

            return Response({
                'success': True,
                'files': FileSystemSerializer(uploaded_files, many=True).data
            })
        except Exception as e:
            logger.error(f"Error uploading documents: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['get'])
    def view_document(self, request, pk=None):
        try:
            fee = self.get_object()
            
            file_id = request.query_params.get('file_id')
            if not file_id:
                return Response(
                    {'error': 'file_id is required as a query parameter'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                file = FileSystem.objects.get(id=file_id)
            except FileSystem.DoesNotExist:
                return Response(
                    {'error': f'No file found with id {file_id}'},
                    status=status.HTTP_404_NOT_FOUND
                )

            if file.user != request.user:
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if file not in fee.document_files.all():
                return Response(
                    {'error': 'File does not belong to this association fee'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                s3_client = boto3.client(
                    's3',
                    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                    config=Config(region_name=settings.AWS_REGION),
                )

                s3_key = str(file.file_path)
                if s3_key.startswith('https://'):
                    s3_key = s3_key.split('.amazonaws.com/')[-1]
                
                logger.debug(f"Generating presigned URL for S3 key: {s3_key}")
                
                presigned_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={
                        'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                        'Key': s3_key,
                        'ResponseContentDisposition': f'inline; filename="{file.file_name}"',
                        'ResponseContentType': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                    },
                    ExpiresIn=21600
                )
                
                logger.debug(f"Generated presigned URL: {presigned_url}")
                
                return Response({
                    'url': presigned_url,
                    'filename': file.file_name,
                    'content_type': mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                })
                
            except Exception as e:
                logger.error(f"Error generating presigned URL for file {file.file_path}: {str(e)}", exc_info=True)
                return Response(
                    {'error': 'Error accessing file'},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

        except Exception as e:
            logger.error(f"Error viewing document: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def _allowed_file(self, filename):
        ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx'}
        return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

    @action(detail=False, methods=['post'], parser_classes=[parsers.MultiPartParser, parsers.FormParser])
    def analyze_document(self, request):
        if 'file' not in request.FILES:
            return Response(
                {'error': 'No file provided'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            uploaded_file = request.FILES['file']
            
            temp_dir = os.path.join(settings.MEDIA_ROOT, 'temp')
            os.makedirs(temp_dir, exist_ok=True)
            file_path = os.path.join(temp_dir, uploaded_file.name)
            
            with open(file_path, 'wb+') as destination:
                for chunk in uploaded_file.chunks():
                    destination.write(chunk)

            results = self._analyze_document(file_path)

            try:
                os.remove(file_path)
            except Exception as e:
                logger.warning(f"Error removing temporary file: {str(e)}")

            return Response({
                'success': True,
                'analysis_results': results
            })
        except Exception as e:
            logger.error(f"Error analyzing document: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def _analyze_document(self, file_path):
        client = Anthropic()

        text_content = ""
        try:
            with open(file_path, 'rb') as file:
                pdf_reader = PyPDF2.PdfReader(file)
                for page in pdf_reader.pages:
                    text_content += page.extract_text() + "\n"
        except Exception as e:
            raise ValueError(f"Error extracting text from PDF: {str(e)}")

        system_prompt = """You are an association fee document analyzer. You will analyze HOA and condo fee documents and extract key information in a structured format."""

        human_prompt = f"""Analyze this association fee document and extract the following information in JSON format:

Document text:
{text_content}

Return ONLY a JSON object with this exact structure:
{{
    "association_name": "<name of HOA/condo association>",
    "fee_type": "<HOA or Condo or Other>",
    "fee_amount": <float>,
    "payment_frequency": "<monthly or quarterly or annually>",
    "start_date": "<YYYY-MM-DD>",
    "end_date": "<YYYY-MM-DD or null>",
    "confidence": <0-1 score>
}}

Rules:
1. Return ONLY valid JSON, no other text
2. Use exact number formats (no commas or currency symbols)
3. Use ISO date format (YYYY-MM-DD)
4. Set confidence based on clarity of information
5. Return null for any fields not found
6. Normalize payment frequency to monthly/quarterly/annually
7. Normalize fee type to HOA/Condo/Other"""

        message = client.messages.create(
            model="claude-3-sonnet-20240229",
            max_tokens=4096,
            temperature=0,
            system=system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": human_prompt
                }
            ]
        )

        try:
            response_text = message.content[0].text
            results = json.loads(response_text)
            print(results)

            required_fields = ['association_name', 'fee_type', 'fee_amount',
                             'payment_frequency', 'start_date']
            for field in required_fields:
                if field not in results:
                    raise ValueError(f"Missing required field: {field}")

            return results

        except json.JSONDecodeError:
            raise ValueError("Claude did not return valid JSON")
        except Exception as e:
            raise ValueError(f"Error processing Claude response: {str(e)}")

    @action(detail=True, methods=['delete'], url_path='delete_document/(?P<file_id>[^/.]+)')
    def delete_document(self, request, pk=None, file_id=None):
        try:
            fee = self.get_object()

            if not file_id:
                return Response(
                    {'error': 'file_id is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            file = get_object_or_404(FileSystem, id=file_id)

            if file.user != request.user:
                return Response(
                    {'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if file not in fee.document_files.all():
                return Response(
                    {'error': 'File does not belong to this association fee'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            AssociationScanResult.objects.filter(file=file).delete()

            if os.path.exists(str(file.file_path)):
                os.remove(str(file.file_path))

            file.delete()

            return Response({'success': True})

        except Exception as e:
            logger.error(f"Error deleting document: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            
            if instance.payments.exists():
                return Response({
                    'error': 'Cannot delete association fee that has payments. Please delete the payments first.',
                    'status': 'False'
                }, status=status.HTTP_400_BAD_REQUEST)
            
            for file in instance.document_files.all():
                if os.path.exists(str(file.file_path)):
                    os.remove(str(file.file_path))
                file.delete()
            
            self.perform_destroy(instance)
            return Response({
                'message': 'Association fee deleted successfully',
                'status': 'True'
            }, status=status.HTTP_200_OK)
            
        except Exception as e:
            logger.error(f"Error deleting association fee: {str(e)}", exc_info=True)
            return Response({
                'error': str(e),
                'status': 'False'
            }, status=status.HTTP_400_BAD_REQUEST)

class AssociationPaymentViewSet(viewsets.ModelViewSet):
    serializer_class = AssociationPaymentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return AssociationPayment.objects.filter(
            association_fee__property__user=self.request.user
        )

    def create(self, request, *args, **kwargs):
        try:
            serializer = self.get_serializer(data=request.data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error(f"Error creating payment: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            serializer = self.get_serializer(instance, data=request.data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
            return Response(serializer.data)
        except Exception as e:
            logger.error(f"Error updating payment: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            self.perform_destroy(instance)
            return Response(
                {'message': 'Payment deleted successfully'},
                status=status.HTTP_200_OK
            )
        except Exception as e:
            logger.error(f"Error deleting payment: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

class AssociationScanResultViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AssociationScanResultSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return AssociationScanResult.objects.filter(user=self.request.user, status='pending')

    @action(detail=False, methods=['post'], parser_classes=[parsers.MultiPartParser, parsers.FormParser])
    def scan_service_docs(self, request):
        if 'documents' not in request.FILES:
            return Response(
                {'error': 'No files provided'},
                status=status.HTTP_400_BAD_REQUEST
            )

        category_id = request.data.get('category_id')
        if not category_id:
            return Response(
                {'error': 'Please select a service category'},
                status=status.HTTP_400_BAD_REQUEST
            )

        files = request.FILES.getlist('documents')
        if not files or files[0].name == '':
            return Response(
                {'error': 'No selected file'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            properties = Property.objects.filter(user=request.user)
            property_list = [
                {"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"}
                for p in properties
            ]

            from services.models import ServiceCategory
            category = get_object_or_404(ServiceCategory, id=category_id, user=request.user)

            results = []
            for file in files:
                if file and self._allowed_file(file.name):
                    filename = file.name
                    file_content = file.read()

                    user_files_dir = os.path.join(
                        settings.MEDIA_ROOT,
                        'user_files',
                        str(request.user.id),
                        'services'
                    )
                    os.makedirs(user_files_dir, exist_ok=True)
                    file_path = os.path.join(user_files_dir, filename)

                    with open(file_path, 'wb') as f:
                        f.write(file_content)

                    try:
                        text = ""
                        with open(file_path, 'rb') as pdf_file:
                            pdf_reader = PyPDF2.PdfReader(pdf_file)
                            for page in pdf_reader.pages:
                                text += page.extract_text()

                        logger.debug(f"Extracted text length: {len(text)}")

                        message = anthropic_client.messages.create(
                            model="claude-3-sonnet-20240229",
                            max_tokens=1000,
                            messages=[{
                                "role": "user",
                                "content": f"""
                                Here are the details of properties:
                                {json.dumps(property_list, indent=2)}

                                This is a {category.name} service agreement.
                                Here is the text from the document:
                                {text}

                                Please analyze this service agreement and return a JSON object with the following fields:
                                - property_id: The ID of the property this service relates to based on address matching
                                - provider_name: The name of the service provider
                                - description: Brief description of the services
                                - start_date: Service start date in YYYY-MM-DD format
                                - end_date: Service end date in YYYY-MM-DD format (can be null if not specified)
                                - payment_frequency: One of: monthly, quarterly, semi_annually, annually, one_time
                                - amount: The payment amount (numeric value only)

                                For payment_frequency, carefully analyze the document for terms like:
                                - "monthly", "per month", "every month", "monthly payment"
                                - "quarterly", "per quarter", "every 3 months", "quarterly payment"
                                - "semi-annually", "every 6 months", "twice a year", "semi-annual"
                                - "annually", "per year", "yearly", "annual payment"
                                - "one-time", "single payment", "one time fee"

                                Return only the JSON object, no other text.
                                """
                            }]
                        )
                        response_content = message.content[0].text
                        analysis = json.loads(response_content)

                        logger.debug(f"AI Analysis result: {analysis}")

                        property_instance = None
                        if analysis.get('property_id'):
                            try:
                                property_instance = Property.objects.get(id=analysis.get('property_id'))
                            except Property.DoesNotExist:
                                logger.warning(f"Property with ID {analysis.get('property_id')} not found")

                        file_system = FileSystem.objects.create(
                            user=request.user,
                            property_id=property_instance,
                            file_name=filename,
                            file_type=file.content_type,
                            file_size=len(file_content),
                            file_path=file_path,
                            object_type='service'
                        )

                        if not property_instance:
                            # Delete file from S3 if property not found
                            if hasattr(file_system.file_path, 'storage') and hasattr(file_system.file_path.storage, 'bucket_name'):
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
                            file_system.delete()
                            raise ValueError("Could not determine property for service document")

                        from services.models import ServiceScanResult
                        scan_result = ServiceScanResult.objects.create(
                            user=request.user,
                            file=file_system,
                            property=property_instance,
                            category_id=category_id,
                            provider_name=analysis.get('provider_name'),
                            description=analysis.get('description'),
                            start_date=datetime.strptime(analysis.get('start_date'), '%Y-%m-%d').date(),
                            end_date=datetime.strptime(analysis.get('end_date'), '%Y-%m-%d').date() if analysis.get('end_date') else None,
                            payment_frequency=analysis.get('payment_frequency'),
                            amount=analysis.get('amount')
                        )
                        results.append(scan_result)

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
                                except Exception as s3_error:
                                    logger.error(f"Error deleting file from S3: {str(s3_error)}", exc_info=True)
                            file_system.delete()
                        
                        if os.path.exists(file_path):
                            os.remove(file_path)
                        logger.error(f"Error processing file {filename}: {str(e)}", exc_info=True)
                        return Response(
                            {'error': f'Error processing {filename}: {str(e)}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

            return Response({
                'success': True,
                'message': f'Successfully processed {len(results)} documents',
                'results': ServiceScanResultSerializer(results, many=True).data
            })

        except Exception as e:
            logger.error(f"Error in scan_service_docs: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=False, methods=['post'], parser_classes=[parsers.MultiPartParser, parsers.FormParser])
    def scan_association_docs(self, request):
        if 'documents' not in request.FILES:
            return Response(
                {'error': 'No files provided'},
                status=status.HTTP_400_BAD_REQUEST
            )

        files = request.FILES.getlist('documents')
        if not files or files[0].name == '':
            return Response(
                {'error': 'No selected file'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            # Get properties for matching
            properties = Property.objects.filter(user=request.user)
            property_list = [{"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"} 
                           for p in properties]

            results = []
            errors = []
            batch_size = 3

            def process_file(file):
                if file and self._allowed_file(file.name):
                    filename = file.name
                    try:
                        file_system = FileSystem.objects.create(
                            user=request.user,
                            file_name=filename,
                            file_type=file.content_type,
                            file_size=file.size,
                            file_path=file,
                            object_type='association_scan'
                        )

                        s3_client = boto3.client(
                            's3',
                            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                            region_name=settings.AWS_REGION
                        )

                        s3_response = s3_client.get_object(
                            Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                            Key=file_system.file_path.name
                        )
                        from io import BytesIO
                        pdf_content = BytesIO(s3_response['Body'].read())
                        pdf_reader = PyPDF2.PdfReader(pdf_content)
                        text_content = ""
                        for page in pdf_reader.pages:
                            text_content += page.extract_text()

                        client = Anthropic()
                        system_prompt = """You are an association fee document analyzer. You will analyze HOA and condo fee documents and extract key information in a structured format."""
                        human_prompt = f"""Here are the details of properties:\n{json.dumps(property_list, indent=2)}\n\nAnalyze this association fee document and extract the following information in JSON format:\n\nDocument text:\n{text_content}\n\nReturn ONLY a JSON object with this exact structure:\n{{\n    \"property_id\": \"<ID of the property this association fee relates to based on address matching, or null if no match found>\",\n    \"association_name\": \"<name of HOA/condo association>\",\n    \"fee_type\": \"<HOA or Condo or Other>\",\n    \"fee_amount\": <float>,\n    \"payment_frequency\": \"<monthly or quarterly or annually>\",\n    \"start_date\": \"<YYYY-MM-DD>\",\n    \"end_date\": \"<YYYY-MM-DD or null>\",\n    \"confidence\": <0-1 score>\n}}\n\nRules:\n1. Return ONLY valid JSON, no other text\n2. Use exact number formats (no commas or currency symbols)\n3. Use ISO date format (YYYY-MM-DD)\n4. Set confidence based on clarity of information\n5. Return null for any fields not found\n6. Normalize payment frequency to monthly/quarterly/annually\n7. Normalize fee type to HOA/Condo/Other\n8. For property_id, try to match the address in the document with the provided property list\n9. If no clear match is found, set property_id to null"""
                        message = client.messages.create(
                            model="claude-3-sonnet-20240229",
                            max_tokens=4096,
                            temperature=0,
                            system=system_prompt,
                            messages=[
                                {
                                    "role": "user",
                                    "content": human_prompt
                                }
                            ]
                        )
                        analysis_results = json.loads(message.content[0].text)
                        
                        # Validate required fields
                        required_fields = ['association_name', 'fee_type', 'fee_amount', 'payment_frequency', 'start_date']
                        missing_fields = [field for field in required_fields if not analysis_results.get(field)]
                        
                        if missing_fields:
                            if 'file_system' in locals():
                                file_system.delete()
                            return {
                                'file': filename,
                                'error': f'Document does not contain required association fee information. Missing fields: {", ".join(missing_fields)}'
                            }
                            
                        property_instance = None
                        if analysis_results.get('property_id'):
                            try:
                                property_instance = Property.objects.get(
                                    id=analysis_results.get('property_id'),
                                    user=request.user
                                )
                            except Property.DoesNotExist:
                                logger.warning(f"Property with ID {analysis_results.get('property_id')} not found")
                        scan_result = AssociationScanResult.objects.create(
                            user=request.user,
                            file=file_system,
                            property=property_instance,  # This can be None
                            association_name=analysis_results.get('association_name'),
                            fee_type=analysis_results.get('fee_type'),
                            fee_amount=analysis_results.get('fee_amount'),
                            payment_frequency=analysis_results.get('payment_frequency'),
                            start_date=datetime.strptime(analysis_results['start_date'], '%Y-%m-%d').date() if analysis_results.get('start_date') else None,
                            end_date=datetime.strptime(analysis_results['end_date'], '%Y-%m-%d').date() if analysis_results.get('end_date') else None,
                            status='pending'  # Set initial status as pending
                        )

                        # Mark previous expired fees for this property as 'replaced'
                        AssociationFee.objects.filter(
                            property=property_instance,
                            status='expired'
                        ).update(status='replaced')

                        return scan_result
                    except Exception as e:
                        if 'file_system' in locals():
                            file_system.delete()
                        logger.error(f"Error processing file {filename}: {str(e)}", exc_info=True)
                        return {'file': filename, 'error': str(e)}
                else:
                    return {'file': getattr(file, 'name', 'unknown'), 'error': 'File type not allowed'}

            # Process files in batches of 3 using threads
            for i in range(0, len(files), batch_size):
                batch = files[i:i+batch_size]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as executor:
                    futures = [executor.submit(process_file, file) for file in batch]
                    for future in concurrent.futures.as_completed(futures):
                        result = future.result()
                        if isinstance(result, AssociationScanResult):
                            results.append(result)
                        else:
                            errors.append(result)

            # Return both successful results and errors
            response_data = {
                'success': True,
                'message': f'Processed {len(files)} documents',
                'results': AssociationScanResultSerializer(results, many=True).data if results else [],
                'errors': errors if errors else []
            }

            # If we have any successful results, return 200 even if there are errors
            if results:
                return Response(response_data, status=status.HTTP_200_OK)
            # If all files failed, return 400
            else:
                return Response(response_data, status=status.HTTP_400_BAD_REQUEST)

        except Exception as e:
            logger.error(f"Error in scan_association_docs: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def _allowed_file(self, filename):
        ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx'}
        return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        scan_result = self.get_object()
        try:
            # Use request data if provided, else fallback to scan_result
            property_id = request.data.get('property_id') or (scan_result.property.id if scan_result.property else None)
            association_name = request.data.get('association_name') or scan_result.association_name
            fee_type = request.data.get('fee_type') or scan_result.fee_type
            fee_amount = request.data.get('fee_amount') or scan_result.fee_amount
            payment_frequency = request.data.get('payment_frequency') or scan_result.payment_frequency

            # Validate required fields
            missing_fields = []
            if not property_id:
                missing_fields.append('property_id')
            if not association_name:
                missing_fields.append('association_name')
            if not fee_type:
                missing_fields.append('fee_type')
            if not fee_amount:
                missing_fields.append('fee_amount')
            if not payment_frequency:
                missing_fields.append('payment_frequency')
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

            association_fee = AssociationFee.objects.create(
                property=property_instance,
                association=association_name,
                fee_type=fee_type,
                fee_amount=fee_amount,
                start_date=scan_result.start_date,
                end_date=scan_result.end_date,  
                payment_frequency=payment_frequency,
                status='active',
                is_active=True
            )

            # Mark previous expired fees for this property as 'replaced'
            AssociationFee.objects.filter(
                property=association_fee.property,
                status='expired'
            ).update(status='replaced')

            # Add the document file to the association fee
            if scan_result.file:
                # Update the file's object_type and link it to the property to make it visible in documents
                scan_result.file.object_type = 'association_fee'
                scan_result.file.property_id = property_instance
                scan_result.file.document_subtype = '-'
                scan_result.file.save()
                association_fee.document_files.add(scan_result.file)

            # Update scan result status
            scan_result.status = 'approved'
            scan_result.save()

            return Response({
                'success': True,
                'message': 'Scan result approved and association fee created',
                'scan_result': AssociationScanResultSerializer(scan_result).data,
                'association_fee': AssociationFeeSerializer(association_fee).data
            })
        except Exception as e:
            logger.error(f"Error approving scan result: {str(e)}", exc_info=True)
            return Response(
                {'success': False, 'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        scan_result = self.get_object()
        
        try:
            # Update scan result status first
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
            if scan_result.file:
                scan_result.file.delete()
            
            return Response({
                'success': True,
                'message': 'Scan result rejected and file deleted',
                'scan_result': AssociationScanResultSerializer(scan_result).data
            })
            
        except Exception as e:
            logger.error(f"Error rejecting scan result: {str(e)}", exc_info=True)
            return Response(
                {'success': False, 'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['post'])
    def analyze_document(self, request, pk=None):
        try:
            file_id = request.query_params.get('file_id')
            if not file_id:
                return Response(
                    {'success': False, 'error': 'file_id is required as a query parameter'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                file = FileSystem.objects.get(id=file_id)
            except FileSystem.DoesNotExist:
                return Response(
                    {'success': False, 'error': f'No file found with id {file_id}'},
                    status=status.HTTP_404_NOT_FOUND
                )

            if file.user != request.user:
                return Response(
                    {'success': False, 'error': 'Unauthorized'},
                    status=status.HTTP_403_FORBIDDEN
                )

            file_path = default_storage.path(file.file_path.name)
            
            text_content = ""
            try:
                with open(file_path, 'rb') as pdf_file:
                    pdf_reader = PyPDF2.PdfReader(pdf_file)
                    for page in pdf_reader.pages:
                        text_content += page.extract_text() + "\n"
            except Exception as e:
                logger.error(f"Error extracting text from PDF: {str(e)}")
                return Response(
                    {'success': False, 'error': f'Error extracting text from PDF: {str(e)}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            client = Anthropic()
            
            system_prompt = """You are an association fee document analyzer. You will analyze HOA and condo fee documents and extract key information in a structured format."""
            
            human_prompt = f"""Analyze this association fee document and extract the following information in JSON format:

Document text:
{text_content}

Return ONLY a JSON object with this exact structure:
{{
    "association_name": "<name of HOA/condo association>",
    "fee_type": "<HOA or Condo or Other>",
    "fee_amount": <float>,
    "payment_frequency": "<monthly or quarterly or annually>",
    "start_date": "<YYYY-MM-DD>",
    "end_date": "<YYYY-MM-DD or null>",
    "confidence": <0-1 score>
}}

Rules:
1. Return ONLY valid JSON, no other text
2. Use exact number formats (no commas or currency symbols)
3. Use ISO date format (YYYY-MM-DD)
4. Set confidence based on clarity of information
5. Return null for any fields not found
6. Normalize payment frequency to monthly/quarterly/annually
7. Normalize fee type to HOA/Condo/Other"""

            message = client.messages.create(
                model="claude-3-sonnet-20240229",
                max_tokens=4096,
                temperature=0,
                system=system_prompt,
                messages=[
                    {
                        "role": "user",
                        "content": human_prompt
                    }
                ]
            )
            
            try:
                response_text = message.content[0].text
                results = json.loads(response_text)
                
                required_fields = ['association_name', 'fee_type', 'fee_amount', 
                                'payment_frequency', 'start_date']
                for field in required_fields:
                    if field not in results:
                        raise ValueError(f"Missing required field: {field}")

                scan_result = AssociationScanResult.objects.create(
                    user=request.user,
                    file=file,
                    association_name=results.get('association_name'),
                    fee_type=results.get('fee_type'),
                    fee_amount=results.get('fee_amount'),
                    payment_frequency=results.get('payment_frequency'),
                    start_date=datetime.strptime(results['start_date'], '%Y-%m-%d').date() if results.get('start_date') else None,
                    end_date=datetime.strptime(results['end_date'], '%Y-%m-%d').date() if results.get('end_date') else None
                )

                return Response({
                    'success': True,
                    'message': 'Document analyzed successfully',
                    'scan_result': AssociationScanResultSerializer(scan_result).data,
                    'analysis': results
                })
                
            except json.JSONDecodeError:
                return Response(
                    {'success': False, 'error': 'Claude did not return valid JSON'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            except Exception as e:
                return Response(
                    {'success': False, 'error': f'Error processing Claude response: {str(e)}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        except Exception as e:
            logger.error(f"Error analyzing document: {str(e)}", exc_info=True)
            return Response(
                {'success': False, 'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=False, methods=['get'], url_path='scan-results')
    def scan_results(self, request):
        results = AssociationScanResult.objects.filter(user=request.user, status='pending')
        data = AssociationScanResultSerializer(results, many=True).data
        return Response({'results': data})
