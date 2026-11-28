import os
import io
import logging
from django.conf import settings
from apps.core.services.storage.base_wrapper import BaseStorageWrapper

logger = logging.getLogger(__name__)


class GoogleDriveStorageWrapper(BaseStorageWrapper):
    """
    Google Drive API Storage Wrapper Implementation.
    Enables file uploads, downloads, deletions, and inter-storage data transfers via Google Drive REST API v3.
    """

    def __init__(self):
        self.folder_id = getattr(settings, 'GOOGLE_DRIVE_FOLDER_ID', os.getenv('GOOGLE_DRIVE_FOLDER_ID', ''))
        self.service_account_file = getattr(settings, 'GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE', os.getenv('GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE', ''))
        self._drive_service = None

    @property
    def service(self):
        """Lazy-loaded Google Drive API service client."""
        if self._drive_service is None and self.service_account_file and os.path.exists(self.service_account_file):
            try:
                from google.oauth2 import service_account
                from googleapiclient.discovery import build

                scopes = ['https://www.googleapis.com/auth/drive.file']
                creds = service_account.Credentials.from_service_account_file(
                    self.service_account_file, scopes=scopes
                )
                self._drive_service = build('drive', 'v3', credentials=creds)
                logger.info("GoogleDriveStorageWrapper: Google Drive API service initialized.")
            except Exception as e:
                logger.error(f"GoogleDriveStorageWrapper: Failed to initialize Google Drive service: {e}")
        return self._drive_service

    def upload_file(self, file_obj, destination_path):
        """
        Uploads a file stream or bytes object to Google Drive folder.
        Returns Google Drive File ID / path string.
        """
        filename = os.path.basename(destination_path)

        if self.service:
            try:
                from googleapiclient.http import MediaIoBaseUpload

                if hasattr(file_obj, 'read'):
                    content = file_obj.read()
                else:
                    content = file_obj

                file_metadata = {'name': filename}
                if self.folder_id:
                    file_metadata['parents'] = [self.folder_id]

                media = MediaIoBaseUpload(io.BytesIO(content), mimetype='application/octet-stream', resumable=True)
                uploaded_file = self.service.files().create(
                    body=file_metadata, media_body=media, fields='id, webViewLink'
                ).execute()

                file_id = uploaded_file.get('id')
                logger.info(f"GoogleDriveStorageWrapper: Uploaded '{filename}' to Google Drive with ID '{file_id}'.")
                return f"gdrive://{file_id}"
            except Exception as e:
                logger.error(f"GoogleDriveStorageWrapper: Upload failed for '{filename}': {e}")
                raise

        # Fallback / Simulation mode when Google Drive credentials are not yet configured
        logger.warning(f"GoogleDriveStorageWrapper: API credentials not active. Simulating Google Drive upload for '{filename}'.")
        return f"gdrive://simulated_{filename}"

    def download_file(self, file_path):
        """
        Downloads a file from Google Drive by File ID / Path as bytes.
        """
        file_id = str(file_path).replace('gdrive://', '').strip()

        if self.service and not file_id.startswith('simulated_'):
            try:
                from googleapiclient.http import MediaIoBaseDownload

                request = self.service.files().get_media(fileId=file_id)
                buf = io.BytesIO()
                downloader = MediaIoBaseDownload(buf, request)

                done = False
                while not done:
                    status, done = downloader.next_chunk()

                buf.seek(0)
                return buf.read()
            except Exception as e:
                logger.error(f"GoogleDriveStorageWrapper: Download failed for file_id '{file_id}': {e}")

        logger.warning(f"GoogleDriveStorageWrapper: API credentials not active or file is simulated '{file_path}'.")
        return None

    def delete_file(self, file_path):
        file_id = str(file_path).replace('gdrive://', '').strip()

        if self.service and not file_id.startswith('simulated_'):
            try:
                self.service.files().delete(fileId=file_id).execute()
                logger.info(f"GoogleDriveStorageWrapper: Deleted file_id '{file_id}' from Google Drive.")
                return True
            except Exception as e:
                logger.error(f"GoogleDriveStorageWrapper: Delete failed for file_id '{file_id}': {e}")
                return False

        logger.info(f"GoogleDriveStorageWrapper: Simulated delete for '{file_path}'.")
        return True

    def get_url(self, file_path):
        file_id = str(file_path).replace('gdrive://', '').strip()
        if self.service and not file_id.startswith('simulated_'):
            try:
                file_info = self.service.files().get(fileId=file_id, fields='webViewLink').execute()
                return file_info.get('webViewLink', f"https://drive.google.com/file/d/{file_id}/view")
            except Exception:
                pass
        return f"https://drive.google.com/file/d/{file_id}/view"

    def file_exists(self, file_path):
        file_id = str(file_path).replace('gdrive://', '').strip()
        if self.service and not file_id.startswith('simulated_'):
            try:
                self.service.files().get(fileId=file_id, fields='id').execute()
                return True
            except Exception:
                return False
        return True

    def generate_presigned_url(self, file_path, expiration=3600):
        return self.get_url(file_path)
