from rest_framework import status
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from typing import Dict, Any, Optional, Callable
from functools import wraps
import logging

logger = logging.getLogger(__name__)

class PropertyError(Exception):
    """Base exception for property-related errors."""
    def __init__(self, message: str = "An error occurred while processing the property.", status_code: int = status.HTTP_400_BAD_REQUEST):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)

class PropertyFileError(PropertyError):
    """Exception for file-related errors."""
    def __init__(self, message: str = "An error occurred while processing the file."):
        super().__init__(message)

class PropertyPermissionError(PropertyError):
    """Exception for permission-related errors."""
    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(message, status.HTTP_403_FORBIDDEN)

def handle_property_error(func: Callable) -> Callable:
    """Decorator to handle property-related errors."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ValidationError as e:
            logger.warning(f"Validation error: {str(e)}")
            # Handle DRF's ValidationError and format the error messages
            error_detail = {}
            if hasattr(e, 'detail'):
                if isinstance(e.detail, dict):
                    # Handle field-specific errors
                    error_detail = {
                        field: [str(error) for error in errors] 
                        for field, errors in e.detail.items()
                    }
                else:
                    # Handle non-field errors
                    error_detail = {'non_field_errors': [str(error) for error in e.detail]}
            else:
                error_detail = {'error': str(e)}
            
            return create_error_response(
                error_detail,
                status.HTTP_400_BAD_REQUEST
            )
        except PropertyPermissionError as e:
            logger.warning(f"Permission error: {str(e)}")
            return create_error_response(str(e), e.status_code)
        except PropertyFileError as e:
            logger.error(f"File error: {str(e)}")
            return create_error_response(str(e), status.HTTP_400_BAD_REQUEST)
        except PropertyError as e:
            logger.error(f"Property error: {str(e)}")
            return create_error_response(str(e), getattr(e, 'status_code', status.HTTP_400_BAD_REQUEST))
        except Exception as e:
            logger.error(f"Unexpected error: {str(e)}", exc_info=True)
            return create_error_response(str(e), status.HTTP_500_INTERNAL_SERVER_ERROR)
    return wrapper

def create_success_response(data: Dict[str, Any], status_code: int = status.HTTP_200_OK) -> Response:
    """Helper function to create standardized success responses."""
    return Response({
        "details": data,
        "status": "True"
    }, status=status_code)

def create_error_response(message: Any, status_code: int = status.HTTP_400_BAD_REQUEST) -> Response:
    """Helper function to create standardized error responses."""
    # If message is already a dict, use it directly
    details = message if isinstance(message, dict) else {"message": str(message)}
    return Response({
        "details": details,
        "status": "False"
    }, status=status_code) 