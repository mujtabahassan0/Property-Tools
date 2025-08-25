from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.http import FileResponse, StreamingHttpResponse
from .models import Document
from .serializers import *
from property.models import Property
import os
import mimetypes
from django.conf import settings
import logging
from rest_framework.parsers import MultiPartParser, FormParser
from filesystem.models import FileSystem
import boto3
from botocore.config import Config
from urllib.parse import urlparse, unquote

logger = logging.getLogger(__name__)

class DocumentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser)
    
    def get_serializer_class(self):
        if self.action == 'create':
            return DocumentCreateSerializer
        elif self.action == 'list':
            return FileSystemSerializer
        return DocumentDetailSerializer

    def get_queryset(self):
        user = self.request.user
        document_type = self.request.query_params.get('document_type', 'all')
        property_id = self.request.query_params.get('property_id')

        queryset = FileSystem.objects.filter(user=self.request.user)

        if document_type != 'all':
            queryset = queryset.filter(object_type=document_type)
        
        if property_id:
            queryset = queryset.filter(property_id=property_id)

        # Exclude files that are only scans and not yet approved
        # Only show files that are not scan types, or are scan types that have been approved and promoted
        scan_types = ['association_scan', 'service_scan', 'insurance_scan', 'lease_scan', 'property_tax_scan']  # add other scan types if needed
        queryset = queryset.exclude(
            object_type__in=scan_types
        ) | queryset.filter(
            object_type='association_fee',
            associationscanresult__status='approved'
        ) | queryset.filter(
            object_type='insurance',
            insurancescanresult__status='approved'
        ) | queryset.filter(
            object_type='service',
            servicescanresult__status='approved'
        )
        
        return queryset.order_by('-created_at')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=True, methods=['get'])
    def view(self, request, pk=None):
        try:
            file = FileSystem.objects.get(id=pk, user=request.user)
            
            if file.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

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

        except FileSystem.DoesNotExist:
            return Response({
                "details": "File not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error viewing document: {str(e)}")
            return Response({
                "details": f"Error viewing document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        try:
            file = FileSystem.objects.get(id=pk, user=request.user)
            
            if file.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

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
                
                # Generate presigned URL with attachment content disposition for download
                presigned_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={
                        'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                        'Key': s3_key,
                        'ResponseContentType': content_type,
                        'ResponseContentDisposition': f'attachment; filename="{file.file_name}"'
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

        except FileSystem.DoesNotExist:
            return Response({
                "details": "File not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error in download: {str(e)}")
            return Response({
                "details": f"Error in download: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['post'])
    def upload(self, request):
        try:
            if not request.user.is_authenticated:
                return Response({
                    "details": "Authentication required",
                    "status": "False"
                }, status=status.HTTP_401_UNAUTHORIZED)

            if 'file' not in request.FILES:
                return Response({
                    "details": "No file provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file = request.FILES['file']
            if not file:
                return Response({
                    "details": "No selected file",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            property_id = request.data.get('property_id')
            document_type = request.data.get('document_type')
            document_sub_type = request.data.get('document_sub_type', 'agreement')

            if not all([property_id, document_type]):
                return Response({
                    "details": "Missing required fields (property_id, document_type)",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                property_instance = Property.objects.get(id=property_id, user=request.user)
            except Property.DoesNotExist:
                return Response({
                    "details": "Property not found",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)

            file_type, _ = mimetypes.guess_type(file.name)
            if not file_type:
                file_type = 'application/octet-stream'

            new_file = FileSystem.objects.create(
                user=request.user,
                property_id=property_instance,
                file_name=file.name,
                file_type=file_type,
                file_size=file.size,
                file_path=file,
                object_type=document_type,
                document_subtype=document_sub_type
            )

            file_url = new_file.file_url
            
            return Response({
                "details": {
                    "message": "Document uploaded successfully",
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
            logger.error(f"Error uploading document: {str(e)}")
            return Response({
                "details": f"Error uploading document: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['get'])
    def document_types(self, request):
        types = [
            {'value': 'all', 'label': 'All Documents'},
            {'value': 'property', 'label': 'Property Documents'},
            {'value': 'lease', 'label': 'Lease Documents'},
            {'value': 'service', 'label': 'Service Documents'},
            {'value': 'insurance', 'label': 'Insurance Documents'},
            {'value': 'loan', 'label': 'Loan Documents'},
            {'value': 'property_tax', 'label': 'Property Tax Documents'},
            {'value': 'association_fee', 'label': 'Association Fee Documents'},
        ]
        return Response(types)

    @action(detail=True, methods=['delete'])
    def delete_document(self, request, pk=None):
        try:
            file = FileSystem.objects.get(id=pk, user=request.user)
            
            if file.user != request.user:
                return Response({
                    "details": "Unauthorized",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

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

                # Delete file from S3
                s3_client.delete_object(
                    Bucket=settings.AWS_STORAGE_BUCKET_NAME,
                    Key=s3_key
                )

                # Delete database record
                file.delete()

                return Response({
                    "details": "Document deleted successfully",
                    "status": "True"
                }, status=status.HTTP_200_OK)

            except s3_client.exceptions.NoSuchKey:
                logger.error(f"File not found in S3 with key: {s3_key}")
                # Even if file is not in S3, delete the database record
                file.delete()
                return Response({
                    "details": "Document record deleted (file was not found in storage)",
                    "status": "True"
                }, status=status.HTTP_200_OK)

            except Exception as e:
                logger.error(f"Error deleting file from S3: {str(e)}", exc_info=True)
                return Response({
                    "details": "Error deleting file from storage",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        except FileSystem.DoesNotExist:
            return Response({
                "details": "Document not found",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Error deleting document: {str(e)}")
            return Response({
                "details": f"Error deleting document: {str(e)}",
                "status": "False"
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