import os
import logging
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from apps.core.services.storage.base_wrapper import BaseStorageWrapper

logger = logging.getLogger(__name__)


class LocalStorageWrapper(BaseStorageWrapper):
    """
    Local Disk File System Storage Wrapper Implementation.
    Handles file upload, download, deletion, and retrieval on the local server filesystem (`media/` directory).
    """

    def __init__(self):
        self.media_root = getattr(settings, 'MEDIA_ROOT', os.path.join(settings.BASE_DIR, 'media'))
        self.media_url = getattr(settings, 'MEDIA_URL', '/media/')
        self._fs = FileSystemStorage(location=self.media_root, base_url=self.media_url)

    def upload_file(self, file_obj, destination_path):
        """
        Saves a file to local disk media storage.
        """
        try:
            saved_path = self._fs.save(destination_path, file_obj)
            logger.info(f"LocalStorageWrapper: Saved file to local storage '{saved_path}'.")
            return saved_path
        except Exception as e:
            logger.error(f"LocalStorageWrapper: Upload error for '{destination_path}': {e}")
            raise

    def download_file(self, file_path):
        """
        Reads local file from media storage as bytes.
        """
        if not file_path:
            return None
        try:
            clean_path = str(file_path).lstrip('/')
            if self._fs.exists(clean_path):
                with self._fs.open(clean_path, 'rb') as f:
                    return f.read()
            # Try absolute path fallback if specified
            if os.path.isabs(file_path) and os.path.exists(file_path):
                with open(file_path, 'rb') as f:
                    return f.read()
        except Exception as e:
            logger.error(f"LocalStorageWrapper: Download error for '{file_path}': {e}")
        return None

    def delete_file(self, file_path):
        """
        Deletes a file from local disk media storage.
        """
        if not file_path:
            return False
        try:
            clean_path = str(file_path).lstrip('/')
            if self._fs.exists(clean_path):
                self._fs.delete(clean_path)
                logger.info(f"LocalStorageWrapper: Deleted local file '{file_path}'.")
                return True
            return False
        except Exception as e:
            logger.error(f"LocalStorageWrapper: Delete error for '{file_path}': {e}")
            return False

    def get_url(self, file_path):
        """
        Returns relative/absolute URL path for local media file.
        """
        if not file_path:
            return ""
        try:
            clean_path = str(file_path).lstrip('/')
            return self._fs.url(clean_path)
        except Exception as e:
            logger.error(f"LocalStorageWrapper: URL generation error for '{file_path}': {e}")
            return f"{self.media_url.rstrip('/')}/{str(file_path).lstrip('/')}"

    def file_exists(self, file_path):
        if not file_path:
            return False
        try:
            clean_path = str(file_path).lstrip('/')
            return self._fs.exists(clean_path) or (os.path.isabs(file_path) and os.path.exists(file_path))
        except Exception as e:
            logger.error(f"LocalStorageWrapper: Existence check error for '{file_path}': {e}")
            return False

    def generate_presigned_url(self, file_path, expiration=3600):
        """
        For local storage, returns the standard media URL.
        """
        return self.get_url(file_path)
