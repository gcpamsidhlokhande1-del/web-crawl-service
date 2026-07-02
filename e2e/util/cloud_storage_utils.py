"""Cloud Storage utilities for handling large files."""

import os
import uuid
from datetime import datetime
from io import BytesIO, StringIO
from typing import Optional, Dict, Any
from urllib.parse import urlparse

from google.cloud import storage
from google.cloud.exceptions import NotFound

from e2e.config.settings import settings
from e2e.util.logging_utils import get_logger

logger = get_logger("web_crawl_service.cloud_storage")


class CloudStorageClient:
    """Client for interacting with Google Cloud Storage."""

    def __init__(self):
        self.bucket_name = settings.storage_bucket
        self.prefix = settings.storage_prefix or "crawled_data/"
        self.client = storage.Client(project=settings.gcp_project)
        self.bucket = self.client.bucket(self.bucket_name) if self.bucket_name else None

    def ensure_bucket_exists(self) -> None:
        """Ensure the bucket exists, create if it doesn't."""
        if not self.bucket_name:
            logger.warning("Storage bucket not configured")
            return

        try:
            if not self.bucket.exists():
                self.bucket.create(location="US")
                logger.info(f"Created storage bucket: {self.bucket_name}")
            else:
                logger.debug(f"Storage bucket exists: {self.bucket_name}")
        except Exception as exc:
            logger.error(f"Failed to ensure bucket exists: {exc}")
            raise

    def upload_content(
        self,
        content: bytes,
        file_name: str,
        source_url: str,
        content_type: str = "application/octet-stream",
        metadata: Optional[Dict[str, str]] = None
    ) -> str:
        """
        Upload content to Cloud Storage.

        Args:
            content: The file content as bytes
            file_name: Name of the file
            source_url: Original source URL
            content_type: MIME type of the content
            metadata: Additional metadata

        Returns:
            The GCS URI of the uploaded file
        """
        if not self.bucket_name or not self.bucket:
            logger.warning("Storage bucket not configured, skipping upload")
            return ""

        try:
            # Generate a unique blob name
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            unique_id = str(uuid.uuid4())[:8]
            blob_name = f"{self.prefix}{timestamp}_{unique_id}_{file_name}"

            # Create blob
            blob = self.bucket.blob(blob_name)
            blob.content_type = content_type

            # Set metadata
            blob_metadata = {
                "source_url": source_url,
                "file_name": file_name,
                "upload_timestamp": datetime.now().isoformat(),
                "content_type": content_type,
            }
            if metadata:
                blob_metadata.update(metadata)
            blob.metadata = blob_metadata

            # Upload content
            blob.upload_from_string(content)

            # Get the GCS URI
            gcs_uri = f"gs://{self.bucket_name}/{blob_name}"
            logger.info(
                f"Uploaded content to Cloud Storage",
                extra={
                    "gcs_uri": gcs_uri,
                    "file_name": file_name,
                    "content_length": len(content),
                    "content_type": content_type,
                }
            )

            return gcs_uri

        except Exception as exc:
            logger.error(f"Failed to upload to Cloud Storage: {exc}")
            return ""

    def download_content(self, gcs_uri: str) -> Optional[bytes]:
        """
        Download content from Cloud Storage.

        Args:
            gcs_uri: The GCS URI (gs://bucket/path)

        Returns:
            The file content as bytes, or None if failed
        """
        try:
            # Parse the URI
            if not gcs_uri.startswith("gs://"):
                raise ValueError(f"Invalid GCS URI: {gcs_uri}")

            path = gcs_uri[5:]  # Remove 'gs://'
            bucket_name, blob_name = path.split("/", 1)

            bucket = self.client.bucket(bucket_name)
            blob = bucket.blob(blob_name)

            content = blob.download_as_bytes()
            logger.debug(
                f"Downloaded content from Cloud Storage",
                extra={"gcs_uri": gcs_uri, "size": len(content)}
            )
            return content

        except Exception as exc:
            logger.error(f"Failed to download from Cloud Storage: {exc}")
            return None

    def delete_content(self, gcs_uri: str) -> bool:
        """
        Delete content from Cloud Storage.

        Args:
            gcs_uri: The GCS URI

        Returns:
            True if deleted, False otherwise
        """
        try:
            if not gcs_uri.startswith("gs://"):
                raise ValueError(f"Invalid GCS URI: {gcs_uri}")

            path = gcs_uri[5:]
            bucket_name, blob_name = path.split("/", 1)

            bucket = self.client.bucket(bucket_name)
            blob = bucket.blob(blob_name)
            blob.delete()

            logger.debug(f"Deleted content from Cloud Storage: {gcs_uri}")
            return True

        except NotFound:
            logger.warning(f"Content not found in Cloud Storage: {gcs_uri}")
            return True
        except Exception as exc:
            logger.error(f"Failed to delete from Cloud Storage: {exc}")
            return False

    def get_metadata(self, gcs_uri: str) -> Optional[Dict[str, Any]]:
        """
        Get metadata for a blob.

        Args:
            gcs_uri: The GCS URI

        Returns:
            Blob metadata as dict, or None if failed
        """
        try:
            if not gcs_uri.startswith("gs://"):
                raise ValueError(f"Invalid GCS URI: {gcs_uri}")

            path = gcs_uri[5:]
            bucket_name, blob_name = path.split("/", 1)

            bucket = self.client.bucket(bucket_name)
            blob = bucket.blob(blob_name)

            blob.reload()
            return {
                "name": blob.name,
                "bucket": blob.bucket.name,
                "size": blob.size,
                "content_type": blob.content_type,
                "metadata": blob.metadata,
                "updated": blob.updated,
                "created": blob.created,
                "uri": gcs_uri,
            }

        except Exception as exc:
            logger.error(f"Failed to get metadata: {exc}")
            return None

    def list_files(
        self,
        prefix: Optional[str] = None,
        max_results: int = 100
    ) -> list[Dict[str, Any]]:
        """
        List files in the bucket.

        Args:
            prefix: Optional prefix to filter
            max_results: Maximum number of results

        Returns:
            List of file metadata
        """
        if not self.bucket:
            return []

        try:
            prefix_to_use = prefix or self.prefix
            blobs = self.bucket.list_blobs(prefix=prefix_to_use, max_results=max_results)

            files = []
            for blob in blobs:
                files.append({
                    "name": blob.name,
                    "size": blob.size,
                    "content_type": blob.content_type,
                    "metadata": blob.metadata,
                    "updated": blob.updated,
                    "uri": f"gs://{self.bucket_name}/{blob.name}",
                })
            return files

        except Exception as exc:
            logger.error(f"Failed to list files: {exc}")
            return []


def get_file_name_from_url(url: str) -> str:
    """Extract file name from URL."""
    parsed = urlparse(url)
    path = parsed.path
    if path:
        file_name = path.split("/")[-1]
        if file_name:
            return file_name
    return f"file_{uuid.uuid4().hex[:8]}.bin"


def get_content_type_from_extension(file_name: str) -> str:
    """Get content type from file extension."""
    extension = file_name.lower().split(".")[-1] if "." in file_name else ""
    content_types = {
        "pdf": "application/pdf",
        "csv": "text/csv",
        "json": "application/json",
        "html": "text/html",
        "htm": "text/html",
        "txt": "text/plain",
        "xml": "application/xml",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "svg": "image/svg+xml",
        "zip": "application/zip",
        "doc": "application/msword",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xls": "application/vnd.ms-excel",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "md": "text/markdown",
        "py": "text/x-python",
        "js": "application/javascript",
        "css": "text/css",
    }
    return content_types.get(extension, "application/octet-stream")


def is_text_file(content_type: str) -> bool:
    """Check if a content type is text-based."""
    text_types = [
        "text/", "application/json", "application/xml",
        "application/javascript", "text/css"
    ]
    content_type_lower = content_type.lower()
    return any(content_type_lower.startswith(t) for t in text_types)