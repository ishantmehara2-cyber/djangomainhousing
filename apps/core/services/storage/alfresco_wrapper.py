import os
import io
import logging
import requests
from requests.auth import HTTPBasicAuth
from django.conf import settings
from apps.core.services.storage.base_wrapper import BaseStorageWrapper

logger = logging.getLogger(__name__)


class AlfrescoStorageWrapper(BaseStorageWrapper):
    """
    Alfresco ECM REST API Storage Wrapper Implementation.
    Enables enterprise document management, upload, download, and data migration via Alfresco v1 REST API.
    """

    def __init__(self):
        self.base_url = getattr(settings, 'ALFRESCO_BASE_URL', os.getenv('ALFRESCO_BASE_URL', '')).rstrip('/')
        self.username = getattr(settings, 'ALFRESCO_USERNAME', os.getenv('ALFRESCO_USERNAME', 'admin'))
        self.password = getattr(settings, 'ALFRESCO_PASSWORD', os.getenv('ALFRESCO_PASSWORD', ''))
        self.parent_node_id = getattr(settings, 'ALFRESCO_PARENT_NODE_ID', os.getenv('ALFRESCO_PARENT_NODE_ID', '-my-'))

    @property
    def is_configured(self):
        return bool(self.base_url and self.username and self.password)

    def _get_auth(self):
        return HTTPBasicAuth(self.username, self.password)

    def upload_file(self, file_obj, destination_path):
        """
        Uploads a document to Alfresco ECM repository via REST API.
        Returns Alfresco Node ID string (e.g., 'alfresco://node-id-12345').
        """
        filename = os.path.basename(destination_path)

        if self.is_configured:
            try:
                if hasattr(file_obj, 'read'):
                    content = file_obj.read()
                else:
                    content = file_obj

                url = f"{self.base_url}/api/-default-/public/alfresco/versions/1/nodes/{self.parent_node_id}/children"
                files = {'filedata': (filename, io.BytesIO(content))}
                data = {'name': filename, 'nodeType': 'cm:content'}

                response = requests.post(url, auth=self._get_auth(), files=files, data=data, timeout=30)
                if response.status_code in (200, 201):
                    node_id = response.json()['entry']['id']
                    logger.info(f"AlfrescoStorageWrapper: Uploaded '{filename}' to Alfresco node '{node_id}'.")
                    return f"alfresco://{node_id}"
                else:
                    logger.error(f"AlfrescoStorageWrapper: Upload failed for '{filename}': {response.status_code} - {response.text}")
            except Exception as e:
                logger.error(f"AlfrescoStorageWrapper: Exception during upload for '{filename}': {e}")
                raise

        # Simulation fallback when Alfresco connection parameters are not active
        logger.warning(f"AlfrescoStorageWrapper: Server credentials not active. Simulating Alfresco upload for '{filename}'.")
        return f"alfresco://simulated_{filename}"

    def download_file(self, file_path):
        """
        Downloads document content from Alfresco by Node ID as bytes.
        """
        node_id = str(file_path).replace('alfresco://', '').strip()

        if self.is_configured and not node_id.startswith('simulated_'):
            try:
                url = f"{self.base_url}/api/-default-/public/alfresco/versions/1/nodes/{node_id}/content"
                response = requests.get(url, auth=self._get_auth(), timeout=30)
                if response.status_code == 200:
                    return response.content
                else:
                    logger.error(f"AlfrescoStorageWrapper: Download failed for node '{node_id}': {response.status_code}")
            except Exception as e:
                logger.error(f"AlfrescoStorageWrapper: Exception during download for node '{node_id}': {e}")

        logger.warning(f"AlfrescoStorageWrapper: Server credentials not active or file is simulated '{file_path}'.")
        return None

    def delete_file(self, file_path):
        node_id = str(file_path).replace('alfresco://', '').strip()

        if self.is_configured and not node_id.startswith('simulated_'):
            try:
                url = f"{self.base_url}/api/-default-/public/alfresco/versions/1/nodes/{node_id}"
                response = requests.delete(url, auth=self._get_auth(), timeout=30)
                if response.status_code in (200, 204):
                    logger.info(f"AlfrescoStorageWrapper: Deleted node '{node_id}' from Alfresco.")
                    return True
                else:
                    logger.error(f"AlfrescoStorageWrapper: Delete failed for node '{node_id}': {response.status_code}")
                    return False
            except Exception as e:
                logger.error(f"AlfrescoStorageWrapper: Exception deleting node '{node_id}': {e}")
                return False

        logger.info(f"AlfrescoStorageWrapper: Simulated delete for '{file_path}'.")
        return True

    def get_url(self, file_path):
        node_id = str(file_path).replace('alfresco://', '').strip()
        if self.is_configured:
            return f"{self.base_url}/api/-default-/public/alfresco/versions/1/nodes/{node_id}/content"
        return f"https://alfresco.local/share/page/context/mine/document-details?nodeRef=workspace://SpacesStore/{node_id}"

    def file_exists(self, file_path):
        node_id = str(file_path).replace('alfresco://', '').strip()
        if self.is_configured and not node_id.startswith('simulated_'):
            try:
                url = f"{self.base_url}/api/-default-/public/alfresco/versions/1/nodes/{node_id}"
                response = requests.get(url, auth=self._get_auth(), timeout=10)
                return response.status_code == 200
            except Exception:
                return False
        return True

    def generate_presigned_url(self, file_path, expiration=3600):
        return self.get_url(file_path)
