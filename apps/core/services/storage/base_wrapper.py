import abc
import logging

logger = logging.getLogger(__name__)


class BaseStorageWrapper(abc.ABC):
    """
    Abstract Base Storage Wrapper Class.
    Defines a unified interface contract for all storage provider implementations
    (S3, Google Drive, Alfresco ECM, Local Disk).
    """

    @abc.abstractmethod
    def upload_file(self, file_obj, destination_path):
        """
        Uploads an in-memory or disk file to the storage provider.
        Returns the saved file path / identifier string.
        """
        pass

    @abc.abstractmethod
    def download_file(self, file_path):
        """
        Downloads a file from the storage provider as bytes / file stream.
        Returns bytes or None.
        """
        pass

    @abc.abstractmethod
    def delete_file(self, file_path):
        """
        Deletes a file from the storage provider.
        Returns True on success, False on failure.
        """
        pass

    @abc.abstractmethod
    def get_url(self, file_path):
        """
        Returns the public or media URL string for the specified file.
        """
        pass

    @abc.abstractmethod
    def file_exists(self, file_path):
        """
        Checks whether the specified file exists in the storage provider.
        Returns Boolean.
        """
        pass

    @abc.abstractmethod
    def generate_presigned_url(self, file_path, expiration=3600):
        """
        Generates a secure temporary access or download URL for private files.
        """
        pass
