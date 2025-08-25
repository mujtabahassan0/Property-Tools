from django.core.files.storage import Storage
from django.conf import settings
import boto3
from botocore.exceptions import ClientError
import os
import uuid
import logging
from urllib.parse import urljoin

logger = logging.getLogger(__name__)

class S3Storage(Storage):
    def __init__(self):
        logger.info("Initializing S3Storage with AWS credentials")
        self.s3_client = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION
        )
        self.bucket_name = settings.AWS_STORAGE_BUCKET_NAME
        self.s3_domain = f"{self.bucket_name}.s3.{settings.AWS_REGION}.amazonaws.com"
        logger.info(f"S3Storage initialized with bucket: {self.bucket_name}")

    # Add deconstruct method for Django migrations
    def deconstruct(self):
        return ('filesystem.storage.S3Storage', [], {})

    def generate_filename(self, filename):
        """
        Generate a unique filename for storage.
        """
        logger.debug(f"Generating filename for: {filename}")
        return self._get_unique_filename(filename)

    def _get_unique_filename(self, filename):
        ext = filename.split('.')[-1]
        unique_name = f"{uuid.uuid4()}.{ext}"
        logger.debug(f"Generated unique filename: {unique_name} for {filename}")
        return unique_name

    def _get_s3_key(self, name):
        logger.debug(f"Generating S3 key for name: {name}")
        
        name = str(name)
        
        name = name.replace('\\', '/').strip('/')
        
        if name.startswith('user_files/'):
            logger.debug(f"Using existing path as S3 key: {name}")
            return name
        
        parts = name.split('/')
        if len(parts) >= 2:
            object_type = parts[-2]
            filename = parts[-1]
            key = f"user_files/{object_type}/{filename}"
            logger.debug(f"Constructed S3 key from parts: {key}")
            return key
        
        logger.debug(f"Using name as S3 key in default location: user_files/{name}")
        return f"user_files/{name}"

    def _normalize_path(self, path):
        if path is None:
            return None
        return str(path).replace('\\', '/').strip('/')

    def _open(self, name, mode='rb'):
        logger.info(f"Opening file from S3: {name}")
        try:
            s3_key = self._get_s3_key(self._normalize_path(name))
            logger.debug(f"Fetching object from S3 - Bucket: {self.bucket_name}, Key: {s3_key}")
            response = self.s3_client.get_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            logger.info(f"Successfully retrieved file from S3: {name}")
            return response['Body']
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                logger.error(f"File not found in S3: {name}")
                raise FileNotFoundError(f"File {name} not found in S3")
            logger.error(f"Error retrieving file from S3: {str(e)}")
            raise

    def _save(self, name, content):
        logger.info(f"Starting file upload to S3: {name}")
        try:
            filename = self._get_unique_filename(os.path.basename(name))
            
            original_path = os.path.dirname(name)
            s3_key = f"{original_path}/{filename}" if original_path else filename
            s3_key = self._get_s3_key(s3_key)
            
            logger.debug(f"Uploading file to S3 - Bucket: {self.bucket_name}, Key: {s3_key}")
            
            content_type = getattr(content, 'content_type', 'application/octet-stream')
            file_size = getattr(content, 'size', None)
            
            extra_args = {
                'ContentType': content_type,
                'ACL': settings.AWS_DEFAULT_ACL
            }
            
            if hasattr(content, 'read'):
                logger.debug("Using upload_fileobj for file-like object")
                content.seek(0)
                self.s3_client.upload_fileobj(
                    content,
                    self.bucket_name,
                    s3_key,
                    ExtraArgs=extra_args
                )
            else:
                logger.debug("Using put_object for bytes/string content")
                self.s3_client.put_object(
                    Bucket=self.bucket_name,
                    Key=s3_key,
                    Body=content,
                    **extra_args
                )
            
            logger.info(f"Successfully uploaded file to S3: {s3_key}")
            return s3_key
        except Exception as e:
            logger.error(f"Error uploading file to S3: {str(e)}", exc_info=True)
            raise Exception(f"Error uploading file to S3: {str(e)}")

    def delete(self, name):
        logger.info(f"Deleting file from S3: {name}")
        try:
            s3_key = self._get_s3_key(name)
            logger.debug(f"Deleting object from S3 - Bucket: {self.bucket_name}, Key: {s3_key}")
            self.s3_client.delete_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            logger.info(f"Successfully deleted file from S3: {name}")
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                logger.warning(f"File not found in S3 during deletion: {name}")
                return
            logger.error(f"Error deleting file from S3: {str(e)}")
            raise

    def exists(self, name):
        logger.debug(f"Checking if file exists in S3: {name}")
        try:
            s3_key = self._get_s3_key(name)
            self.s3_client.head_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            logger.debug(f"File exists in S3: {name}")
            return True
        except ClientError:
            logger.debug(f"File does not exist in S3: {name}")
            return False

    def url(self, name):
        s3_key = self._get_s3_key(name)
        url = f"https://{self.s3_domain}/{s3_key}"
        logger.debug(f"Generated S3 URL: {url}")
        return url

    def size(self, name):
        logger.debug(f"Getting file size from S3: {name}")
        try:
            s3_key = self._get_s3_key(name)
            response = self.s3_client.head_object(
                Bucket=self.bucket_name,
                Key=s3_key
            )
            size = response['ContentLength']
            logger.debug(f"File size from S3: {size} bytes")
            return size
        except ClientError as e:
            if hasattr(self, '_file_size_cache') and name in self._file_size_cache:
                logger.debug(f"Using cached file size for {name}: {self._file_size_cache[name]} bytes")
                return self._file_size_cache[name]
            logger.error(f"Error getting file size from S3: {str(e)}")
            return None  # Return None instead of 0 to indicate size is unknown 