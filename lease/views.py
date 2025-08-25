from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action, parser_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
from datetime import timedelta
from django.db.models import Case, When, Value, IntegerField
from .models import Lease, LeaseScanResult, DefaultLease
from .serializers import (
    LeaseScanApprovalSerializer,
    LeaseScanResultCreateSerializer,
    LeaseSerializer,
    LeaseCreateUpdateSerializer,
    LeaseScanResultSerializer,
    FileSystemSerializer,
    DefaultLeaseSerializer
)
from auth_app.authentication import JWTAuthentication
from filesystem.models import FileSystem
import os
import mimetypes
from django.utils.text import get_valid_filename
import PyPDF2
import anthropic
import json
import logging
from django.http import FileResponse
from finance.models import Account
from property.models import Property
from django.conf import settings
from anthropic import Anthropic
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
import boto3
from botocore.config import Config
from urllib.parse import urlparse, unquote
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
import concurrent.futures
from datetime import datetime

logger = logging.getLogger(__name__)

class LeaseViewSet(viewsets.ModelViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return LeaseCreateUpdateSerializer
        return LeaseSerializer

    def get_queryset(self):
        today = timezone.now().date()
        sixty_days = today + timedelta(days=60)

        return Lease.objects.filter(
            property__user=self.request.user
        ).annotate(
            priority=Case(
                When(end_date__range=[today, sixty_days], then=Value(1)),
                When(end_date__gt=sixty_days, start_date__lte=today, then=Value(2)),
                When(start_date__gt=today, then=Value(3)),
                When(end_date__lt=today, then=Value(4)),
                default=Value(5),
                output_field=IntegerField(),
            )
        ).order_by('priority', 'start_date')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

    def create(self, request, *args, **kwargs):
        try:
            files = request.FILES.getlist('lease_docs')
            data = request.data.copy()
            # Only keep fields shown in the screenshot
            allowed_fields = ['property', 'rent', 'start_date', 'end_date']
            data = {k: v for k, v in data.items() if k in allowed_fields}
            # Map 'rent' to 'monthly_rent' for serializer
            if 'rent' in data:
                data['monthly_rent'] = data.pop('rent')
            serializer = self.get_serializer(data=data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            lease = serializer.save()

            # Mark previous expired leases for this property as 'replaced'
            Lease.objects.filter(
                property=lease.property,
                status='expired'
            ).update(status='replaced')

            file_ids = []
            for file in files:
                file_record = FileSystem.objects.create(
                    user=request.user,
                    property_id=lease.property,
                    file_name=file.name,
                    file_type=file.content_type,
                    file_size=file.size,
                    file_path=file,
                    object_type='lease',
                    object_id=lease.id
                )
                file_ids.append(file_record.id)

            if file_ids:
                lease.document_files.set(file_ids)

            # Generate financial forecast for the lease
            lease.generate_financial_forecast()

            lease.save()
            response_data = self.get_serializer(lease, context={'request': request}).data
            response_data['files'] = FileSystemSerializer(
                FileSystem.objects.filter(object_type='lease', object_id=lease.id),
                many=True,
                context={'request': request}
            ).data
            return Response(response_data, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error(f"Error creating lease: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['POST'])
    def upload_docs(self, request, pk=None):
        lease = self.get_object()

        if 'lease_docs' not in request.FILES:
            return Response({
                "success": False,
                "files": []
            }, status=status.HTTP_400_BAD_REQUEST)

        files = request.FILES.getlist('lease_docs')
        if not files:
            return Response({
                "success": False,
                "files": []
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            uploaded_files = []

            for file in files:
                filename = get_valid_filename(file.name)

                # Create FileSystem record with S3 storage
                new_file = FileSystem.objects.create(
                    user=request.user,
                    property_id=lease.property,
                    file_name=filename,
                    file_type=file.content_type,
                    file_size=file.size,
                    file_path=file,  # This will automatically use S3 storage
                    object_type='lease',
                    object_id=lease.id
                )

                uploaded_files.append({
                    "id": new_file.id,
                    "file_name": new_file.file_name,
                    "file_type": new_file.file_type,
                    "file_size": new_file.file_size,
                    "file_path": str(new_file.file_path),
                    "file_url": str(new_file.file_path),
                    "created_at": new_file.created_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                })

            return Response({
                "success": True,
                "files": uploaded_files
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error uploading lease documents: {str(e)}", exc_info=True)
            return Response({
                "success": False,
                "files": []
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def get_lease(self, request, pk=None):
        lease = self.get_object()
        files = FileSystem.objects.filter(object_type='lease', object_id=lease.id)
        file_serializer = FileSystemSerializer(files, many=True, context={'request': request})
        from lease.models import LeaseForecast
        forecasts = LeaseForecast.objects.filter(original_lease=lease)
        from lease.serializers import LeaseForecastSerializer
        forecast_serializer = LeaseForecastSerializer(forecasts, many=True, context={'request': request})

        # Property address string
        property_address = f"{lease.property.address1}, {lease.property.city}" if hasattr(lease.property, 'address1') else str(lease.property)

        # Status logic
        today = timezone.now().date()
        days_until_end = (lease.end_date - today).days
        if lease.end_date < today:
            status = "Expired"
        elif days_until_end <= 60:
            status = "Renewal Soon"
        else:
            status = "Active"

        return Response({
            'id': lease.id,
            'property_id': lease.property.id,
            'property_address': property_address,
            'start_date': lease.start_date.strftime('%b %d, %Y'),
            'end_date': lease.end_date.strftime('%b %d, %Y'),
            'monthly_rent': f"${lease.monthly_rent:,.0f}",
            'status': status,
            'files': file_serializer.data,
            'forecasts': forecast_serializer.data
        })

    @action(detail=False, methods=['GET'])
    def scan_lease(self, request):
        scan_results = LeaseScanResult.objects.filter(
            user=request.user,
            status='pending'
        )
        properties = Property.objects.filter(user=request.user)

        from auth_app.models import UserSettings
        default_management_fee = UserSettings.get_setting(
            request.user.id, 'lease', 'default_management_fee'
        )
        default_repairs = UserSettings.get_setting(
            request.user.id, 'lease', 'default_monthly_repairs'
        )

        return Response({
            'scan_results': LeaseScanResultSerializer(scan_results, many=True).data,
            'properties': [{"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"} for p in properties],
            'default_management_fee': default_management_fee,
            'default_repairs': default_repairs
        })

    @action(detail=False, methods=['POST'])
    def scan_lease_docs(self, request):
        try:
            serializer = LeaseScanResultCreateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            files = request.FILES.getlist('documents')
            if not files:
                return Response({
                    'success': False,
                    'error': 'No files provided'
                }, status=status.HTTP_400_BAD_REQUEST)

            properties = Property.objects.filter(user=request.user)
            property_list = [{"id": p.id, "address": f"{p.address1}, {p.city}, {p.state}"}
                           for p in properties]

            results = []
            errors = []
            client = Anthropic(api_key=settings.ANTHROPIC_API_KEY)
            batch_size = 3

            def process_file(file):
                try:
                    filename = get_valid_filename(file.name)
                    file_content = file.read()
                    file_size = len(file_content)

                    import io
                    text = ""
                    pdf_file = io.BytesIO(file_content)
                    pdf_reader = PyPDF2.PdfReader(pdf_file)
                    for page in pdf_reader.pages:
                        text += page.extract_text()

                    message = client.messages.create(
                        model="claude-3-sonnet-20240229",
                        max_tokens=1000,
                        system="You are a helpful assistant that analyzes lease documents and extracts key information.",
                        messages=[
                            {
                                "role": "user",
                                "content": f"""
                                Here are the details of properties:
                                {json.dumps(property_list, indent=2)}

                                Here is the text from a lease document:
                                {text}

                                Please analyze this lease document and return a JSON object with the following fields:
                                - property_id: The ID of the property this lease likely relates to based on address matching
                                - tenant_name: The full name of the tenant
                                - monthly_rent: The monthly rent amount (numeric value only)
                                - security_deposit: The security deposit amount (numeric value only)
                                - start_date: Lease start date in YYYY-MM-DD format
                                - end_date: Lease end date in YYYY-MM-DD format

                                Return only the JSON object, no other text.
                                """
                            }
                        ]
                    )

                    response_content = message.content[0].text
                    analysis = json.loads(response_content)

                    # Validate required fields
                    required_fields = ['property_id', 'tenant_name', 'monthly_rent', 'start_date', 'end_date']
                    missing_fields = [field for field in required_fields if not analysis.get(field)]
                    
                    if missing_fields:
                        raise ValueError(f"Missing required fields: {', '.join(missing_fields)}")

                    try:
                        property_instance = Property.objects.get(
                            id=analysis.get('property_id'),
                            user=request.user
                        )
                    except Property.DoesNotExist:
                        raise ValueError(f"Property with ID {analysis.get('property_id')} not found")

                    file_obj = ContentFile(file_content, name=filename)
                    file_obj.content_type = file.content_type
                    file_obj.size = file_size

                    file_system = FileSystem.objects.create(
                        user=request.user,
                        property_id=property_instance,
                        file_name=filename,
                        file_type=file.content_type or 'application/pdf',
                        file_size=file_size,
                        file_path=file_obj,
                        object_type='lease_scan'
                    )

                    scan_result = LeaseScanResult.objects.create(
                        user=request.user,
                        file=file_system,
                        property=property_instance,
                        tenant_name=analysis.get('tenant_name'),
                        monthly_rent=analysis.get('monthly_rent'),
                        security_deposit=analysis.get('security_deposit'),
                        start_date=analysis.get('start_date'),
                        end_date=analysis.get('end_date')
                    )

                    # Defensive check for security_deposit
                    if scan_result.security_deposit in [None, '', 'null']:
                        scan_result.security_deposit = scan_result.monthly_rent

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
                    
                    logger.error(f"Error processing {getattr(file, 'name', 'unknown')}: {str(e)}")
                    return {'file': getattr(file, 'name', 'unknown'), 'error': str(e)}

            # Process files in batches of 3 using threads
            for i in range(0, len(files), batch_size):
                batch = files[i:i+batch_size]
                with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as executor:
                    futures = [executor.submit(process_file, file) for file in batch]
                    for future in concurrent.futures.as_completed(futures):
                        result = future.result()
                        if isinstance(result, LeaseScanResult):
                            # Validate the scan result has all required fields
                            if not all([
                                result.tenant_name,
                                result.monthly_rent,
                                result.start_date,
                                result.end_date
                            ]):
                                errors.append({
                                    'file': result.file.file_name,
                                    'error': 'Missing required fields in scan result'
                                })
                                result.delete()
                            else:
                                results.append(result)
                        else:
                            errors.append(result)

            success = len(errors) == 0
            processed = len(results)
            failed = len(errors)
            if processed and failed:
                message = f"{processed} files processed successfully, but {failed} files were not processed because they did not have the required values."
            elif processed:
                message = f"Successfully processed {processed} document{'s' if processed > 1 else ''}."
            elif failed:
                message = f"All files failed to process. {failed} file{'s' if failed > 1 else ''} did not have the required values."
            else:
                message = "No files processed."

            # Return 400 status code if there are any errors or no successful results
            if errors or not results:
                return Response({
                    'success': False,
                    'message': message,
                    'results': LeaseScanResultSerializer(results, many=True).data,
                    'errors': errors
                }, status=status.HTTP_400_BAD_REQUEST)

            return Response({
                'success': True,
                'message': message,
                'results': LeaseScanResultSerializer(results, many=True).data,
                'errors': errors
            })

        except Exception as e:
            logger.error(f"Error in scan_lease_docs: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'])
    def approve_lease_scan(self, request, pk=None):
        try:
            result = LeaseScanResult.objects.get(id=pk)

            if result.user != request.user:
                return Response({
                    'success': False,
                    'error': 'Unauthorized'
                }, status=status.HTTP_403_FORBIDDEN)

            if result.status != 'pending':
                return Response({
                    'success': False,
                    'error': 'Can only approve pending scan results'
                }, status=status.HTTP_400_BAD_REQUEST)

            # Use request data if provided, else fallback to scan result
            property_id = request.data.get('property_id') or (result.property.id if result.property else None)
            tenant_name = request.data.get('tenant_name') or result.tenant_name
            monthly_rent = request.data.get('monthly_rent') or result.monthly_rent
            security_deposit = request.data.get('security_deposit') or result.security_deposit
            start_date = request.data.get('start_date') or result.start_date
            end_date = request.data.get('end_date') or result.end_date

            # Validate required fields
            missing_fields = []
            if not property_id:
                missing_fields.append('property_id')
            if not tenant_name:
                missing_fields.append('tenant_name')
            if not monthly_rent:
                missing_fields.append('monthly_rent')
            if not start_date:
                missing_fields.append('start_date')
            if not end_date:
                missing_fields.append('end_date')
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

            # Parse dates if needed
            def parse_date_if_str(value):
                if isinstance(value, str):
                    return datetime.strptime(value, "%Y-%m-%d").date()
                return value
            start_date = parse_date_if_str(start_date)
            end_date = parse_date_if_str(end_date)

            # Defensive check for security_deposit
            if security_deposit in [None, '', 'null']:
                security_deposit = monthly_rent

            lease = Lease.objects.create(
                property=property_instance,
                tenant_name=tenant_name,
                monthly_rent=monthly_rent,
                security_deposit=security_deposit,
                start_date=start_date,
                end_date=end_date,
                management_fee_percentage=getattr(result, 'management_fee_percentage', 0),
                repairs_budget_percentage=getattr(result, 'repairs_budget_percentage', 0),
                status='active' if start_date <= timezone.now().date() <= end_date else 'pending'
            )

            # Update the file to link it to the new lease
            if result.file:
                result.file.object_type = 'lease'
                result.file.object_id = lease.id
                result.file.property_id = property_instance
                result.file.document_subtype = '-'
                result.file.save()
                lease.document_files.add(result.file)

            # Update the scan result status
            result.status = 'approved'
            result.save()

            # Mark previous expired leases for this property as 'replaced'
            Lease.objects.filter(
                property=lease.property,
                status='expired'
            ).update(status='replaced')

            # Generate financial forecast for the lease
            lease.generate_financial_forecast()

            lease.save()
            response_data = self.get_serializer(lease, context={'request': request}).data
            response_data['files'] = FileSystemSerializer(
                FileSystem.objects.filter(object_type='lease', object_id=lease.id),
                many=True,
                context={'request': request}
            ).data
            return Response(response_data, status=status.HTTP_201_CREATED)

        except LeaseScanResult.DoesNotExist:
            return Response({
                'success': False,
                'error': 'Scan result not found'
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error approving lease scan: {str(e)}")
            return Response({
                'success': False,
                'error': f'Error approving lease scan: {str(e)}'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'])
    def reject_lease_scan(self, request, pk=None):
        try:
            result = LeaseScanResult.objects.get(id=pk)

            if result.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            if result.status != 'pending':
                return Response({
                    "details": "Can only reject pending scan results",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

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

            return Response({
                "details": "Lease scan rejected and file deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except LeaseScanResult.DoesNotExist:
            return Response({
                "details": "Scan result not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error rejecting lease scan: {str(e)}")
            return Response({
                "details": f"Error rejecting lease scan: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'], url_path='view_doc/(?P<file_id>[^/.]+)')
    def view_doc(self, request, pk=None, file_id=None):
        try:
            # First verify the lease exists and user has access
            try:
                lease = self.get_object()
            except Lease.DoesNotExist:
                logger.error(f"Lease not found - lease_id: {pk}")
                return Response({
                    "details": "Lease not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            if lease.property.user != request.user:
                logger.error(f"Unauthorized access attempt to lease {pk} by user {request.user.id}")
                return Response({
                    "details": "Unauthorized access to lease",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            # Then verify the file exists and belongs to this lease
            try:
                file = FileSystem.objects.get(
                    id=file_id,
                    object_type='lease',
                    object_id=pk
                )
            except FileSystem.DoesNotExist:
                logger.error(f"File not found - file_id: {file_id}, lease_id: {pk}")
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            # Double check file ownership
            if file.user != request.user:
                logger.error(f"Unauthorized file access attempt - file_id: {file_id}, user: {request.user.id}")
                return Response({
                    "details": "Unauthorized access to file",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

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
                
                logger.debug(f"Generating presigned URL for S3 key: {s3_key}")
                
                content_type = mimetypes.guess_type(file.file_name)[0] or 'application/octet-stream'
                
                presigned_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={
                        'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                        'Key': s3_key,
                        'ResponseContentType': content_type,
                        'ResponseContentDisposition': f'inline; filename="{file.file_name}"'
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
                logger.error(f"Error generating presigned URL: {str(e)}", exc_info=True)
                return Response({
                    "details": "Error accessing file",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        except Exception as e:
            logger.error(f"Error viewing document: {str(e)}")
            return Response({
                "details": f"Error viewing document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def get_lease_files(self, request, pk=None):
        lease = self.get_object()
        files = FileSystem.objects.filter(object_type='lease', object_id=lease.id)

        serializer = FileSystemSerializer(files, many=True, context={'request': request})

        return Response({
            'lease_id': lease.id,
            'tenant_name': lease.tenant_name,
            'files': serializer.data
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['DELETE'], url_path='delete_lease_file/(?P<file_id>[^/.]+)')
    def delete_lease_file(self, request, pk=None, file_id=None):
        try:
            try:
                lease = self.get_object()
            except Lease.DoesNotExist:
                return Response({
                    "details": "Lease not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            try:
                file = FileSystem.objects.get(id=file_id)
            except FileSystem.DoesNotExist:
                return Response({
                    "details": "File not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            if file.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            if file.object_type != 'lease' or str(file.object_id) != str(pk):
                return Response({
                    "details": "File does not belong to the specified lease",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file_name = file.file_name
            file.delete()

            return Response({
                "details": f"File '{file_name}' deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error deleting lease file: {str(e)}")
            return Response({
                "details": f"Error deleting file: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['DELETE'])
    def delete_lease(self, request, pk=None):
        try:
            lease = self.get_object()

            files = FileSystem.objects.filter(object_type='lease', object_id=lease.id)
            file_count = files.count()

            file_names = list(files.values_list('file_name', flat=True))

            for file in files:
                try:
                    file.delete()
                except Exception as e:
                    logger.error(f"Error deleting file {file.id} - {file.file_name}: {str(e)}")

            lease_id = lease.id
            tenant_name = lease.tenant_name
            property_address = f"{lease.property.address1}, {lease.property.city}"

            lease.delete()

            return Response({
                "details": f"Lease for {tenant_name} at {property_address} deleted successfully along with {file_count} associated files",
                "status": "True",
                "deleted_lease_id": lease_id,
                "deleted_files": file_names
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error deleting lease with files: {str(e)}")
            return Response({
                "details": f"Error deleting lease: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            data = request.data.copy()

            # Handle new file uploads
            files = request.FILES.getlist('lease_docs')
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
                    object_type='lease',
                    object_id=instance.id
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
                    object_type='lease',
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
                        LeaseScanResult.objects.filter(file=file).delete()
                        logger.info(f"Deleted related LeaseScanResult records for file {file.id}")
                        
                        # Delete the file record
                        file.delete()
                        logger.info(f"File {file.id} successfully deleted")
                        
                    except Exception as e:
                        logger.error(f"Error deleting file {file.id}: {str(e)}", exc_info=True)
                        continue
                        
            except Exception as e:
                logger.error(f"Error processing deleted_documents: {str(e)}", exc_info=True)

            # Update the instance with new data
            if 'document_files' in data:
                data.pop('document_files')

            serializer = self.get_serializer(instance, data=data, partial=True)
            serializer.is_valid(raise_exception=True)

            try:
                property_id = request.data.get('property')
                if property_id:
                    property_instance = Property.objects.get(
                        id=property_id,
                        user=request.user
                    )
                else:
                    property_instance = instance.property
            except Property.DoesNotExist:
                return Response({
                    "details": "Property not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            # Remove deleted_documents from validated_data if present
            if 'deleted_documents' in serializer.validated_data:
                serializer.validated_data.pop('deleted_documents')

            lease = serializer.save(property=property_instance)

            # Add new files to the ManyToMany field (append, don't overwrite)
            if new_file_ids:
                lease.document_files.add(*new_file_ids)

            if instance.property != property_instance:
                FileSystem.objects.filter(
                    object_type='lease',
                    object_id=lease.id
                ).update(property_id=property_instance)

            if any(field in request.data for field in ['monthly_rent', 'start_date', 'end_date']):
                repairs_budget = request.data.get('repairs_budget_percentage', 0)
                lease.generate_financial_forecast(repairs_budget_percentage=repairs_budget)

            # Get all files associated with this lease
            all_files = FileSystem.objects.filter(object_type='lease', object_id=lease.id)
            
            response_data = self.get_serializer(lease, context={'request': request}).data
            response_data['documents'] = [
                {
                    'id': f.id,
                    'file_name': f.file_name,
                    'file_type': f.file_type,
                    'file_size': f.file_size,
                    'file_url': f.file_url if hasattr(f, 'file_url') else None,
                    'created_at': f.created_at
                } for f in all_files
            ]
            
            # Remove document_files since it's redundant
            if 'document_files' in response_data:
                del response_data['document_files']

            return Response({
                "details": "Lease updated successfully",
                "status": "True",
                "data": response_data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error updating lease: {str(e)}")
            return Response({
                "details": f"Error updating lease: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def partial_update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            
            complete_data = {
                'property': instance.property.id,
                'tenant_name': instance.tenant_name,
                'start_date': instance.start_date,
                'end_date': instance.end_date,
                'monthly_rent': instance.monthly_rent,
                'security_deposit': instance.security_deposit,
                'management_fee_percentage': instance.management_fee_percentage,
                'repairs_budget_percentage': instance.repairs_budget_percentage
            }
            
            for key, value in request.data.items():
                complete_data[key] = value
                
            serializer = self.get_serializer(instance, data=complete_data, partial=True)
            serializer.is_valid(raise_exception=True)
            
            try:
                property_id = request.data.get('property')
                if property_id:
                    property_instance = Property.objects.get(
                        id=property_id,
                        user=request.user
                    )
                else:
                    property_instance = instance.property
            except Property.DoesNotExist:
                return Response({
                    "details": "Property not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            update_data = {}
            for key, value in request.data.items():
                if key != 'property':
                    update_data[key] = value
                    
            lease = serializer.save(property=property_instance, **update_data)

            if instance.property != property_instance:
                FileSystem.objects.filter(
                    object_type='lease',
                    object_id=lease.id
                ).update(property_id=property_instance)

            if any(field in request.data for field in ['monthly_rent', 'start_date', 'end_date']):
                repairs_budget = request.data.get('repairs_budget_percentage', 0)
                lease.generate_financial_forecast(repairs_budget_percentage=repairs_budget)

            return Response({
                "details": "Lease updated successfully",
                "status": "True",
                "data": LeaseSerializer(lease).data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error updating lease: {str(e)}")
            return Response({
                "details": f"Error updating lease: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['POST'])
    def add_forecast(self, request, pk=None):
        try:
            lease = self.get_object()
            
            if lease.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            forecast_id = request.data.get('forecast_id')
            logger.info(f"Attempting to add forecast {forecast_id} to lease {pk}")
            
            if not forecast_id:
                return Response({
                    "details": "forecast_id is required",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            from forecast.models import Forecast
            try:
                logger.info(f"Looking up forecast with ID {forecast_id} for user {request.user.id}")
                base_forecast = Forecast.objects.get(
                    id=forecast_id,
                    user=request.user,
                    is_active=True,
                    forecast_type__in=['lease', 'comprehensive']
                )
                logger.info(f"Found forecast: {base_forecast.name} (Type: {base_forecast.forecast_type})")

                from lease.models import LeaseForecast
                lease_forecast = LeaseForecast.objects.create(
                    property=lease.property,
                    original_lease=lease,
                    base_forecast=base_forecast,
                    name=base_forecast.name,
                    tenant_name=lease.tenant_name,
                    start_date=lease.end_date,  
                    end_date=lease.end_date + timedelta(days=365*3),  
                    base_monthly_rent=lease.monthly_rent,
                    base_security_deposit=lease.security_deposit,
                    payment_frequency=lease.payment_frequency,
                    is_active=True
                )

                lease_forecast.generate_forecast_periods()

                return Response({
                    "details": "Forecast added to lease successfully",
                    "status": "True",
                    "forecast_id": lease_forecast.id
                }, status=status.HTTP_200_OK)

            except Forecast.DoesNotExist:
                logger.error(f"Forecast not found: ID {forecast_id}, user {request.user.id}")
                return Response({
                    "details": "Forecast not found or not active",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

        except Exception as e:
            logger.error(f"Error adding forecast to lease: {str(e)}")
            return Response({
                "details": f"Error adding forecast to lease: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def view_forecasts(self, request, pk=None):
        try:
            lease = self.get_object()
            
            if lease.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            from lease.models import LeaseForecast
            forecasts = LeaseForecast.objects.filter(
                original_lease=lease
            ).select_related(
                'base_forecast',
                'property'
            ).prefetch_related(
                'forecast_periods'
            )

            from lease.serializers import LeaseForecastSerializer
            serializer = LeaseForecastSerializer(forecasts, many=True)

            return Response({
                "details": "Lease forecasts retrieved successfully",
                "status": "True",
                "forecasts": serializer.data
            })

        except Exception as e:
            logger.error(f"Error retrieving lease forecasts: {str(e)}")
            return Response({
                "details": f"Error retrieving lease forecasts: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'], url_path='view_forecast/(?P<forecast_id>[^/.]+)')
    def view_forecast(self, request, pk=None, forecast_id=None):
        try:
            lease = self.get_object()
            
            if lease.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            from lease.models import LeaseForecast
            forecast = LeaseForecast.objects.select_related(
                'base_forecast',
                'property',
                'original_lease'
            ).prefetch_related(
                'forecast_periods'
            ).get(
                id=forecast_id,
                original_lease=lease
            )

            from lease.serializers import LeaseForecastSerializer
            serializer = LeaseForecastSerializer(forecast)

            return Response({
                "details": "Lease forecast retrieved successfully",
                "status": "True",
                "forecast": serializer.data
            })

        except LeaseForecast.DoesNotExist:
            return Response({
                "details": "Forecast not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error retrieving lease forecast: {str(e)}")
            return Response({
                "details": f"Error retrieving lease forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['GET'])
    def check_forecast(self, request, pk=None):
        try:
            lease = self.get_object()
            
            if lease.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            from lease.models import LeaseForecast
            existing_forecast = LeaseForecast.objects.filter(
                property=lease.property,
                is_active=True
            ).first()

            return Response({
                "details": "Forecast check completed",
                "status": "True",
                "has_forecast": existing_forecast is not None,
                "forecast_id": existing_forecast.id if existing_forecast else None
            })

        except Exception as e:
            logger.error(f"Error checking lease forecast: {str(e)}")
            return Response({
                "details": f"Error checking lease forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['DELETE'], url_path='delete_forecast/(?P<forecast_id>[^/.]+)')
    def delete_forecast(self, request, pk=None, forecast_id=None):
        try:
            lease = self.get_object()
            
            if lease.property.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            from lease.models import LeaseForecast
            forecast = LeaseForecast.objects.get(
                id=forecast_id,
                original_lease=lease
            )
            forecast.delete()

            return Response({
                "details": "Lease forecast deleted successfully",
                "status": "True"
            })

        except LeaseForecast.DoesNotExist:
            return Response({
                "details": "Forecast not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error deleting lease forecast: {str(e)}")
            return Response({
                "details": f"Error deleting lease forecast: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class DefaultLeaseViewSet(viewsets.ViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = DefaultLeaseSerializer

    def get_default_lease(self):
        default_lease, created = DefaultLease.objects.get_or_create(id=1)
        return default_lease

    def list(self, request):
        try:
            default_lease = self.get_default_lease()
            serializer = DefaultLeaseSerializer(default_lease)
            return Response({
                "details": "Default lease settings retrieved successfully",
                "status": "True",
                "data": serializer.data
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error retrieving default lease settings: {str(e)}")
            return Response({
                "details": f"Error retrieving default lease settings: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def put(self, request):
        try:
            default_lease = self.get_default_lease()
            serializer = DefaultLeaseSerializer(default_lease, data=request.data, partial=True)
            
            if serializer.is_valid():
                serializer.save()
                return Response({
                    "details": "Default lease settings updated successfully",
                    "status": "True",
                    "data": serializer.data
                }, status=status.HTTP_200_OK)
            else:
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Error updating default lease settings: {str(e)}")
            return Response({
                "details": f"Error updating default lease settings: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def update(self, request, pk=None):
        return self.put(request)
