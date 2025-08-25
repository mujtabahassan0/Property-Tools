from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from auth_app.authentication import JWTAuthentication
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from werkzeug.utils import secure_filename
from anthropic import Anthropic
import pandas as pd
import json
import os
import logging
import mimetypes
from datetime import datetime
from .models import Property, PropertyScanResult, PropertyImage
from .serializers import (
    PropertySerializer,
    PropertyCreateUpdateSerializer,
    PropertyScanResultSerializer,
    FileSystemSerializer
)
from filesystem.models import FileSystem
from django.conf import settings
from django.shortcuts import get_object_or_404
import boto3
from botocore.client import Config
from urllib.parse import unquote
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
import io
from typing import Dict, Any, Optional
from rest_framework.exceptions import APIException
from property.services import FileService
from .views.property_views import PropertyViewSet
from .views.scan_views import PropertyScanViewSet
from .views.image_views import PropertyImageViewSet
from .utils import log_error

logger = logging.getLogger(__name__)

class PropertyError(APIException):
    """Base exception for property-related errors."""
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = 'An error occurred while processing the property.'

    def __init__(self, detail: Optional[str] = None, status_code: Optional[int] = None):
        if status_code is not None:
            self.status_code = status_code
        super().__init__(detail or self.default_detail)

class PropertyFileError(PropertyError):
    """Exception for file-related errors."""
    default_detail = 'An error occurred while processing the file.'

class PropertyPermissionError(PropertyError):
    """Exception for permission-related errors."""
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = 'You do not have permission to perform this action.'

def handle_property_error(func):
    """Decorator to standardize error handling in property views."""
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except PropertyError as e:
            log_error(f"Property error", e)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=e.status_code)
        except Exception as e:
            log_error(f"Unexpected error", e)
            return Response({
                "details": "An unexpected error occurred",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    return wrapper

__all__ = [
    'PropertyViewSet',
    'PropertyScanViewSet',
    'PropertyImageViewSet',
]