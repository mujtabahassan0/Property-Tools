"""
Utility functions for the property app.

This module contains reusable utility functions that are used across different
parts of the property app, including file handling, response formatting,
and other common operations.
"""
from typing import Dict, Any, Optional
from rest_framework.response import Response
from rest_framework import status
import os
import mimetypes
from django.conf import settings
import logging
from werkzeug.utils import secure_filename
from urllib.parse import unquote
import boto3
from botocore.client import Config

logger = logging.getLogger(__name__)

def create_success_response(data: Dict[str, Any], status_code: int = status.HTTP_200_OK) -> Response:
    """
    Create a standardized success response.
    
    Args:
        data: The response data
        status_code: HTTP status code (default: 200)
        
    Returns:
        Response object with standardized format
    """
    return Response({
        "details": data,
        "status": "True"
    }, status=status_code)

def get_file_path(file) -> Optional[str]:
    """
    Get the physical file path for a file object.
    
    Args:
        file: The file object
        
    Returns:
        Optional[str]: The file path if found, None otherwise
    """
    if isinstance(file.file_path, str) and os.path.exists(file.file_path):
        return file.file_path

    if hasattr(file.file_path, 'path') and os.path.exists(file.file_path.path):
        return file.file_path.path

    if file.file_path:
        potential_path = os.path.join(settings.MEDIA_ROOT, str(file.file_path))
        if os.path.exists(potential_path):
            return potential_path

    return None

def get_s3_client():
    """
    Get configured S3 client.
    
    Returns:
        boto3.client: Configured S3 client
    """
    return boto3.client(
        's3',
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        config=Config(region_name=settings.AWS_REGION),
    )

def get_s3_key(file_path: str) -> str:
    """
    Generate proper S3 key from file path.
    
    Args:
        file_path: Original file path
        
    Returns:
        str: Properly formatted S3 key
    """
    s3_key = str(file_path).replace('\\', '/').strip('/')
    
    if s3_key.startswith('https://'):
        s3_key = s3_key.split('.amazonaws.com/')[-1]
        s3_key = unquote(s3_key)

    if not s3_key.startswith('user_files/'):
        s3_key = f"user_files/{s3_key}"
        
    return s3_key

def get_content_type(filename: str) -> str:
    """
    Get content type for a file.
    
    Args:
        filename: Name of the file
        
    Returns:
        str: Content type of the file
    """
    return mimetypes.guess_type(filename)[0] or 'application/octet-stream'

def secure_file_name(filename: str) -> str:
    """
    Create a secure version of a filename.
    
    Args:
        filename: Original filename
        
    Returns:
        str: Secure filename
    """
    return secure_filename(filename)

def log_error(message: str, error: Exception = None, level: str = 'error') -> None:
    """
    Standardized error logging.
    
    Args:
        message: Error message
        error: Exception object (optional)
        level: Logging level (default: error)
    """
    log_message = f"{message}"
    if error:
        log_message += f": {str(error)}"
    
    if level == 'error':
        logger.error(log_message, exc_info=bool(error))
    elif level == 'warning':
        logger.warning(log_message)
    elif level == 'info':
        logger.info(log_message) 