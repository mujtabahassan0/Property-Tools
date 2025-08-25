from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from auth_app.authentication import JWTAuthentication
import boto3
from botocore.client import Config
import mimetypes
import logging
from django.conf import settings
from ..models import PropertyImage, Property
from .base import handle_property_error, create_success_response, PropertyPermissionError

logger = logging.getLogger(__name__)

class PropertyImageViewSet(viewsets.ModelViewSet):
    """ViewSet for managing property images."""
    
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser)

    def get_queryset(self):
        return Property.objects.filter(
            user=self.request.user
        ).select_related('user')

    @handle_property_error
    @action(detail=True, methods=['post'])
    def upload_image(self, request, pk=None):
        property = self.get_object()
        if property.user != request.user:
            raise PropertyPermissionError()

        image_file = request.FILES.get('image')
        if not image_file:
            return create_success_response(
                {"message": "No image provided"},
                status.HTTP_400_BAD_REQUEST
            )

        image_obj = PropertyImage.objects.create(
            property=property,
            image=image_file
        )

        return create_success_response({
            "message": "Image uploaded successfully",
            "image_url": image_obj.image.url
        })

    @handle_property_error
    @action(detail=True, methods=['post'])
    def upload_images(self, request, pk=None):
        property = self.get_object()
        if property.user != request.user:
            raise PropertyPermissionError()

        images = request.FILES.getlist('images')
        if not images:
            return create_success_response(
                {"message": "No images provided"},
                status.HTTP_400_BAD_REQUEST
            )

        image_objs = []
        for img in images:
            image_obj = PropertyImage.objects.create(
                property=property,
                image=img
            )
            image_objs.append(image_obj)

        return create_success_response({
            "message": "Images uploaded successfully",
            "images": [img.image.url for img in image_objs]
        })

    @handle_property_error
    @action(detail=True, methods=['get'])
    def view_image(self, request, pk=None, image_id=None):
        property = self.get_object()
        if property.user != request.user:
            raise PropertyPermissionError()

        # Get image_id from query params if not provided as path param
        if image_id is None:
            image_id = request.query_params.get('image_id')

        if not image_id:
            return create_success_response(
                {"message": "Image ID is required"},
                status.HTTP_400_BAD_REQUEST
            )

        try:
            image_obj = PropertyImage.objects.get(id=image_id, property=property)
        except PropertyImage.DoesNotExist:
            return create_success_response(
                {"message": "Image not found"},
                status.HTTP_404_NOT_FOUND
            )

        try:
            file_field = image_obj.image
            file_name = file_field.name

            s3_client = boto3.client(
                's3',
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                config=Config(region_name=settings.AWS_REGION),
            )

            content_type = mimetypes.guess_type(file_name)[0] or 'application/octet-stream'
            presigned_url = s3_client.generate_presigned_url(
                'get_object',
                Params={
                    'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                    'Key': file_name,
                    'ResponseContentType': content_type,
                    'ResponseContentDisposition': f'inline; filename="{file_field.name.split("/")[-1]}"'
                },
                ExpiresIn=21600  # 6 hours
            )

            return create_success_response({
                "url": presigned_url,
                "file_name": file_field.name.split('/')[-1],
                "content_type": content_type
            })

        except Exception as e:
            logger.error(f"Error generating presigned URL: {str(e)}", exc_info=True)
            return create_success_response(
                {"message": f"Error accessing image: {str(e)}"},
                status.HTTP_500_INTERNAL_SERVER_ERROR
            ) 