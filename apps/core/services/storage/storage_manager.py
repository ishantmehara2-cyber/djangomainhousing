import os
import io
import logging
from django.conf import settings

from apps.core.services.storage.local_wrapper import LocalStorageWrapper
from apps.core.services.storage.s3_wrapper import S3StorageWrapper
from apps.core.services.storage.google_drive_wrapper import GoogleDriveStorageWrapper
from apps.core.services.storage.alfresco_wrapper import AlfrescoStorageWrapper

logger = logging.getLogger(__name__)


class StorageManager:
    """
    Unified Storage Factory & Data Migration Manager.
    Allows easy switching between storage backends ('local', 's3', 'google_drive', 'alfresco')
    and enables inter-storage data transfers and migrations via unified APIs.
    """

    def __init__(self):
        self._wrappers = {
            'local': LocalStorageWrapper(),
            's3': S3StorageWrapper(),
            'google_drive': GoogleDriveStorageWrapper(),
            'alfresco': AlfrescoStorageWrapper(),
        }

    def get_wrapper(self, provider_name='s3'):
        """
        Returns requested storage wrapper instance ('local', 's3', 'google_drive', 'alfresco').
        Defaults to 's3'.
        """
        key = str(provider_name).strip().lower()
        if key not in self._wrappers:
            logger.warning(f"StorageManager: Provider '{key}' not recognized. Falling back to 's3'.")
            key = 's3'
        return self._wrappers[key]

    def get_default_wrapper(self):
        """
        Returns active default storage wrapper as configured in settings.
        """
        default_provider = getattr(settings, 'DEFAULT_STORAGE_PROVIDER', 's3')
        return self.get_wrapper(default_provider)

    def transfer_file(self, file_path, source_provider='s3', target_provider='google_drive', target_destination_path=None):
        """
        Transfers/Migrates a file directly from one storage provider to another via API.
        Examples:
        - Transfer local media file to AWS S3
        - Transfer S3 file to Google Drive
        - Transfer S3 file to Alfresco ECM
        """
        source_wrapper = self.get_wrapper(source_provider)
        target_wrapper = self.get_wrapper(target_provider)

        filename = os.path.basename(file_path)
        dest_path = target_destination_path or f"transferred/{filename}"

        logger.info(f"StorageManager: Initiating file transfer for '{filename}' from '{source_provider}' -> '{target_provider}'...")

        # 1. Download file content bytes from source provider
        file_bytes = source_wrapper.download_file(file_path)
        if not file_bytes:
            err_msg = f"StorageManager: Failed to download source file '{file_path}' from provider '{source_provider}'."
            logger.error(err_msg)
            return {'success': False, 'error': err_msg}

        # 2. Upload file content bytes to target provider via API
        try:
            file_stream = io.BytesIO(file_bytes)
            target_path = target_wrapper.upload_file(file_stream, dest_path)
            target_url = target_wrapper.get_url(target_path)

            logger.info(f"StorageManager: Successfully transferred '{filename}' from '{source_provider}' to '{target_provider}' ({target_path}).")
            return {
                'success': True,
                'filename': filename,
                'source_provider': source_provider,
                'source_path': file_path,
                'target_provider': target_provider,
                'target_path': target_path,
                'target_url': target_url
            }
        except Exception as e:
            err_msg = f"StorageManager: Error during target upload to '{target_provider}': {e}"
            logger.error(err_msg)
            return {'success': False, 'error': err_msg}


# Global Manager Instance
storage_manager = StorageManager()
