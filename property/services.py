from typing import List, Dict, Any, Optional, BinaryIO
from datetime import date
import os
import logging
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from dateutil.relativedelta import relativedelta
from django.core.files.uploadedfile import UploadedFile
import mimetypes
import boto3
from botocore.client import Config

from .models import Property, PropertyScanResult
from filesystem.models import PropertyFileRelation, FileSystem
from finance.models import FinancialForecast, Account
from .utils import (
    get_file_path,
    get_s3_client,
    get_s3_key,
    get_content_type,
    secure_file_name,
    log_error
)

logger = logging.getLogger(__name__)

class FileService:
    """Service class for handling file operations."""

    @staticmethod
    def create_file_record(
        user,
        file: UploadedFile,
        property_instance: Optional[Property] = None,
        document_subtype: str = 'other',
        object_type: str = 'property',
        object_id: Optional[int] = None
    ) -> FileSystem:
        """
        Create a file record in the database and store the file.
        
        Args:
            user: The user who owns the file
            file: The uploaded file
            property_instance: Optional property instance to associate with
            document_subtype: Type of document
            object_type: Type of object this file belongs to
            object_id: ID of the object this file belongs to
            
        Returns:
            FileSystem: The created file record
        """
        filename = secure_file_name(file.name)
        file_type = get_content_type(filename)

        return FileSystem.objects.create(
            user=user,
            property_id=property_instance,
            file_name=filename,
            file_path=file,  # FileSystem model handles S3 storage
            file_type=file_type,
            file_size=file.size,
            document_subtype=document_subtype,
            object_type=object_type,
            object_id=object_id or (property_instance.id if property_instance else None)
        )

    @staticmethod
    def get_presigned_url(file_record: FileSystem, expires_in: int = 21600) -> Dict[str, str]:
        """
        Generate a presigned URL for accessing a file in S3.
        
        Args:
            file_record: The file record
            expires_in: URL expiration time in seconds (default 6 hours)
            
        Returns:
            Dict containing URL and file information
        """
        s3_client = get_s3_client()
        s3_key = get_s3_key(file_record.file_path.name)
        content_type = get_content_type(file_record.file_name)
        
        presigned_url = s3_client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                'Key': s3_key,
                'ResponseContentType': content_type,
                'ResponseContentDisposition': f'inline; filename="{file_record.file_name}"'
            },
            ExpiresIn=expires_in
        )

        return {
            "url": presigned_url,
            "file_name": file_record.file_name,
            "content_type": content_type
        }

    @staticmethod
    def delete_file(file_record: FileSystem) -> None:
        """
        Delete a file and its record.
        
        Args:
            file_record: The file record to delete
        """
        try:
            file_record.delete()  # FileSystem model handles S3 deletion
            logger.info(f"Successfully deleted file: {file_record.file_name}")
        except Exception as e:
            log_error(f"Error deleting file {file_record.file_name}", e)
            raise

class PropertyFileService:
    """Service class for handling property file operations."""

    @staticmethod
    def delete_file(file) -> None:
        """
        Delete a single file and its database record.
        
        Args:
            file: The file object to delete
        """
        logger.info(f"Attempting to delete file: {file.file_name} at path: {file.file_path}")

        file_path = get_file_path(file)

        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
                logger.info(f"Successfully deleted physical file at {file_path}")
            except Exception as e:
                log_error(f"Error deleting physical file {file_path}", e)
        else:
            logger.warning(f"No valid file path found for file {file.id} - {file.file_name}")

        try:
            file.delete()
            logger.info(f"Successfully deleted file record from database")
        except Exception as e:
            log_error(f"Error deleting file record", e)

    @staticmethod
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

class PropertyService:
    """Service class for handling property operations."""

    @staticmethod
    def delete_property(property_instance: Property) -> None:
        """
        Delete a property and all its associated files.
        
        Args:
            property_instance: The property to delete
        """
        try:
            logger.info(f"Deleting property ID: {property_instance.id} with address: {property_instance.address1}")

            # Delete associated files
            related_files = list(property_instance.files.all())
            direct_files = list(property_instance.document_files.all())
            all_files = related_files + direct_files

            logger.info(f"Found {len(all_files)} files to delete: {len(related_files)} from M2M, {len(direct_files)} from direct FK")

            for file in all_files:
                PropertyFileService.delete_file(file)

            # Delete property file relations
            PropertyFileRelation.objects.filter(property=property_instance).delete()

            # Delete the property
            property_instance.delete()
            logger.info(f"Property {property_instance.id} successfully deleted")

        except Exception as e:
            logger.error(f"Error deleting property: {str(e)}")
            raise

class FinancialForecastService:
    """Service class for handling financial forecast operations."""

    def __init__(self, property_instance: Property):
        self.property = property_instance

    def generate_forecast(self) -> None:
        """
        Generate financial forecasts for the property from purchase date to today.
        """
        logger.info(f"Starting generate_financial_forecast for property ID: {self.property.id}")

        try:
            self._clear_existing_forecasts()
            accounts_dict = self._get_required_accounts()
            self._generate_forecast_entries(accounts_dict)
            logger.info("Financial forecast generation complete!")

        except Exception as e:
            logger.error(f"Error in generate_financial_forecast: {str(e)}")
            raise

    def _clear_existing_forecasts(self) -> None:
        """Delete all existing financial forecasts."""
        self.property.financial_forecasts.all().delete()

    def _get_required_accounts(self) -> Dict[str, int]:
        """Get the required accounts for forecast generation."""
        required_roles = ['CASH', 'RENTAL_INCOME']
        if self.property.management_fee_percentage:
            required_roles.append('PROPERTY_MANAGEMENT')

        logger.info(f"Required roles: {required_roles}")
        accounts = Account.objects.filter(
            user=self.property.user,
            role__in=required_roles
        ).values_list('role', 'id')
        return dict(accounts)

    def _generate_forecast_entries(self, accounts_dict: Dict[str, int]) -> None:
        """Generate forecast entries for each month."""
        current_date = self.property.purchase_date
        while current_date <= date.today():
            logger.info(f"Generating entries for {current_date}")
            forecast_items = []

            if self.property.monthly_rent:
                forecast_items.extend(self._create_rent_entries(current_date, accounts_dict))
                
                if self.property.management_fee_percentage:
                    forecast_items.extend(self._create_management_fee_entries(current_date, accounts_dict))

            if forecast_items:
                FinancialForecast.objects.bulk_create(forecast_items)

            current_date = current_date.replace(day=1) + relativedelta(months=1)

    def _create_rent_entries(self, current_date: date, accounts_dict: Dict[str, int]) -> List[FinancialForecast]:
        """Create rent-related forecast entries."""
        return [
            FinancialForecast(
                date=current_date,
                description=f"Rent for {current_date.strftime('%B %Y')}",
                debit_amount=self.property.monthly_rent,
                credit_amount=0,
                account_id=accounts_dict['CASH'],
                property=self.property,
                source_type='lease',
                is_forecast=False
            ),
            FinancialForecast(
                date=current_date,
                description=f"Rent for {current_date.strftime('%B %Y')}",
                debit_amount=0,
                credit_amount=self.property.monthly_rent,
                account_id=accounts_dict['RENTAL_INCOME'],
                property=self.property,
                source_type='lease',
                is_forecast=False
            )
        ]

    def _create_management_fee_entries(self, current_date: date, accounts_dict: Dict[str, int]) -> List[FinancialForecast]:
        """Create management fee forecast entries."""
        management_fee = self.property.monthly_rent * (self.property.management_fee_percentage / 100)
        logger.info(f"Adding management fee entries ({self.property.management_fee_percentage}%)")
        
        return [
            FinancialForecast(
                date=current_date,
                description=f"Property management fee for {current_date.strftime('%B %Y')}",
                debit_amount=management_fee,
                credit_amount=0,
                account_id=accounts_dict['PROPERTY_MANAGEMENT'],
                property=self.property,
                source_type='lease',
                is_forecast=False
            ),
            FinancialForecast(
                date=current_date,
                description=f"Property management fee for {current_date.strftime('%B %Y')}",
                debit_amount=0,
                credit_amount=management_fee,
                account_id=accounts_dict['CASH'],
                property=self.property,
                source_type='lease',
                is_forecast=False
            )
        ]

class PropertyScanService:
    """Service class for handling property scan operations."""

    @classmethod
    def approve_scan(cls, scan_result: PropertyScanResult) -> Property:
        """
        Approve a scan result and create a new Property instance.
        
        Args:
            scan_result: The scan result to approve
            
        Returns:
            Property: The newly created property instance
        """
        try:
            property = Property.objects.create(
                user=scan_result.user,
                address1=scan_result.address1,
                address2=scan_result.address2,
                city=scan_result.city,
                state=scan_result.state,
                zip_code=scan_result.zip_code,
                purchase_price=scan_result.purchase_price,
                purchase_date=scan_result.purchase_date,
                bedrooms=scan_result.bedrooms,
                bathrooms=scan_result.bathrooms,
                square_feet=scan_result.square_feet,
                zestimate=scan_result.zestimate,
                source_scan_file=scan_result.file
            )
            scan_result.status = PropertyScanResult.STATUS_APPROVED
            scan_result.save()
            return property
        except Exception as e:
            logger.error(f"Error creating property: {str(e)}")
            raise

    @classmethod
    def bulk_approve(cls, result_ids: List[int], user_id: int) -> int:
        """
        Approve multiple scan results at once.
        
        Args:
            result_ids: List of scan result IDs to approve
            user_id: ID of the user performing the approval
            
        Returns:
            int: Number of successfully approved results
        """
        results = PropertyScanResult.objects.filter(
            id__in=result_ids,
            user_id=user_id,
            status=PropertyScanResult.STATUS_PENDING
        )

        success_count = 0
        for result in results:
            try:
                cls.approve_scan(result)
                success_count += 1
            except Exception as e:
                logger.error(f"Error approving scan result {result.id}: {str(e)}")
                continue

        return success_count

    @classmethod
    def bulk_reject(cls, result_ids: List[int], user_id: int) -> int:
        """
        Reject multiple scan results at once.
        
        Args:
            result_ids: List of scan result IDs to reject
            user_id: ID of the user performing the rejection
            
        Returns:
            int: Number of rejected results
        """
        try:
            update_count = PropertyScanResult.objects.filter(
                id__in=result_ids,
                user_id=user_id,
                status=PropertyScanResult.STATUS_PENDING
            ).update(status=PropertyScanResult.STATUS_REJECTED)
            return update_count
        except Exception as e:
            logger.error(f"Error bulk rejecting scan results: {str(e)}")
            raise
