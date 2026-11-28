import os
import io
import logging
import boto3
from botocore.exceptions import ClientError, BotoCoreError
from django.conf import settings
from django.core.files.storage import default_storage

from apps.core.services.storage.base_wrapper import BaseStorageWrapper

logger = logging.getLogger(__name__)


class S3StorageWrapper(BaseStorageWrapper):
    """
    AWS S3 (and S3-Compatible) Storage Wrapper Implementation.
    Default primary storage engine for The Home First platform.
    """

    def __init__(self):
        self.use_s3 = getattr(settings, 'USE_S3', False)
        self.bucket_name = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '')
        self.region_name = getattr(settings, 'AWS_S3_REGION_NAME', 'ap-south-1')
        self.endpoint_url = getattr(settings, 'AWS_S3_ENDPOINT_URL', None)
        self.access_key = getattr(settings, 'AWS_ACCESS_KEY_ID', '')
        self.secret_key = getattr(settings, 'AWS_SECRET_ACCESS_KEY', '')

        self._s3_client = None

    def _is_placeholder_creds(self):
        return (
            not self.access_key or self.access_key == 'your_access_key' or
            not self.secret_key or self.secret_key == 'your_secret_key' or
            not self.bucket_name or self.bucket_name == 'your_bucket_name'
        )

    @property
    def client(self):
        """Lazy-initialized boto3 client instance."""
        if self._is_placeholder_creds():
            return None
        if self._s3_client is None and self.access_key and self.secret_key:
            try:
                self._s3_client = boto3.client(
                    's3',
                    aws_access_key_id=self.access_key,
                    aws_secret_access_key=self.secret_key,
                    region_name=self.region_name,
                    endpoint_url=self.endpoint_url
                )
            except Exception as e:
                logger.error(f"S3StorageWrapper: Failed to initialize boto3 client: {e}")
        return self._s3_client

    def upload_file(self, file_obj, destination_path):
        try:
            if self.use_s3 and self.client and not self._is_placeholder_creds():
                saved_path = default_storage.save(destination_path, file_obj)
                logger.info(f"S3StorageWrapper: Saved file to S3 '{saved_path}'.")
                return saved_path
            else:
                saved_path = default_storage.save(destination_path, file_obj)
                logger.info(f"S3StorageWrapper: Saved file to local storage '{saved_path}'.")
                return saved_path
        except Exception as e:
            logger.error(f"S3StorageWrapper: Upload error for '{destination_path}': {e}")
            raise

    def download_file(self, file_path):
        """
        Downloads a file from S3 / storage as bytes stream.
        """
        if not file_path:
            return None

        if self.use_s3 and self.client and not self._is_placeholder_creds():
            try:
                key = str(file_path).lstrip('/')
                buf = io.BytesIO()
                self.client.download_fileobj(self.bucket_name, key, buf)
                buf.seek(0)
                return buf.read()
            except (ClientError, BotoCoreError) as e:
                logger.error(f"S3StorageWrapper: Download error for '{file_path}' from S3: {e}")

        try:
            if default_storage.exists(file_path):
                with default_storage.open(file_path, 'rb') as f:
                    return f.read()
        except Exception as e:
            logger.error(f"S3StorageWrapper: Download error for '{file_path}' from default_storage: {e}")
        return None

    def delete_file(self, file_path):
        if not file_path:
            return False
        try:
            if default_storage.exists(file_path):
                default_storage.delete(file_path)
                logger.info(f"S3StorageWrapper: Deleted file '{file_path}'.")
                return True
            return False
        except Exception as e:
            logger.error(f"S3StorageWrapper: Delete error for '{file_path}': {e}")
            return False

    def get_url(self, file_path):
        if not file_path:
            return ""
        try:
            return default_storage.url(file_path)
        except Exception as e:
            logger.error(f"S3StorageWrapper: URL generation error for '{file_path}': {e}")
            return str(file_path)

    def file_exists(self, file_path):
        if not file_path:
            return False
        try:
            return default_storage.exists(file_path)
        except Exception as e:
            logger.error(f"S3StorageWrapper: Existence check error for '{file_path}': {e}")
            return False

    def generate_presigned_url(self, file_path, expiration=3600):
        if not self.use_s3 or not self.client or self._is_placeholder_creds():
            return self.get_url(file_path)

        try:
            key = str(file_path).lstrip('/')
            url = self.client.generate_presigned_url(
                'get_object',
                Params={'Bucket': self.bucket_name, 'Key': key},
                ExpiresIn=expiration
            )
            return url
        except (ClientError, BotoCoreError) as e:
            logger.error(f"S3StorageWrapper: Presigned URL error for '{file_path}': {e}")
            return self.get_url(file_path)
