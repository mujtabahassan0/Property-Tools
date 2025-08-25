import boto3
from django.conf import settings
import logging

logger = logging.getLogger(__name__)

def test_s3_connection():
    try:
        # Initialize the S3 client
        s3_client = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION
        )
        
        # Try to list objects in the bucket
        response = s3_client.list_objects_v2(
            Bucket=settings.AWS_STORAGE_BUCKET_NAME,
            MaxKeys=1
        )
        
        logger.info("Successfully connected to S3 bucket")
        logger.info(f"Bucket contents: {response}")
        return True
        
    except Exception as e:
        logger.error(f"Failed to connect to S3: {str(e)}", exc_info=True)
        return False

if __name__ == "__main__":
    test_s3_connection() 