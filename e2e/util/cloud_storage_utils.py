"""Cloud Storage utilities for handling large files."""

import os
import uuid
import time
import mimetypes
from datetime import datetime
from io import BytesIO, StringIO
from typing import Optional, Dict, Any, List
from urllib.parse import urlparse

from google.cloud import storage
from google.cloud.exceptions import NotFound, Forbidden, Conflict
from google.api_core import retry, exceptions

from e2e.config.settings import settings
from e2e.util.logging_utils import get_logger

logger = get_logger("web_crawl_service.cloud_storage")


class CloudStorageClient:
    """Client for interacting with Google Cloud Storage."""

    def __init__(self, bucket_name: Optional[str] = None, prefix: Optional[str] = None):
        """
        Initialize Cloud Storage client.

        Args:
            bucket_name: Name of the GCS bucket (defaults to settings.storage_bucket)
            prefix: Prefix for blob names (defaults to settings.storage_prefix)
        """
        self.bucket_name = bucket_name or settings.storage_bucket
        self.prefix = prefix or settings.storage_prefix or "crawled_data/"

        # Initialize client with project
        self.project_id = settings.gcp_project
        self.client = storage.Client(project=self.project_id) if self.project_id else storage.Client()

        # Get or create bucket
        self.bucket = None
        if self.bucket_name:
            self.bucket = self.client.bucket(self.bucket_name)
            self.ensure_bucket_exists()

    def ensure_bucket_exists(self) -> bool:
        """
        Ensure the bucket exists, create if it doesn't.

        Returns:
            True if bucket exists or was created, False otherwise
        """
        if not self.bucket_name:
            logger.warning("Storage bucket not configured")
            return False

        try:
            if not self.bucket.exists():
                logger.info(f"Bucket {self.bucket_name} does not exist, creating...")
                self.bucket.create(location="US")
                logger.info(f"Successfully created bucket: {self.bucket_name}")
            else:
                logger.debug(f"Bucket exists: {self.bucket_name}")
            return True
        except Forbidden as exc:
            logger.error(f"Permission denied to access bucket {self.bucket_name}: {exc}")
            return False
        except Exception as exc:
            logger.error(f"Failed to ensure bucket exists: {exc}")
            return False

    def _detect_content_type(self, file_name: str, content: Optional[bytes] = None) -> str:
        """
        Detect content type from file name and content.

        Args:
            file_name: Name of the file
            content: Optional file content for better detection

        Returns:
            Detected content type
        """
        # First try using mimetypes
        content_type, encoding = mimetypes.guess_type(file_name)

        if content_type:
            return content_type

        # Fallback: detect from extension
        extension = file_name.lower().split(".")[-1] if "." in file_name else ""

        # Comprehensive content type mapping
        content_types = {
            # Text files
            "txt": "text/plain",
            "text": "text/plain",
            "md": "text/markdown",
            "markdown": "text/markdown",
            "html": "text/html",
            "htm": "text/html",
            "xml": "application/xml",
            "json": "application/json",
            "yaml": "application/yaml",
            "yml": "application/yaml",
            "toml": "application/toml",
            "csv": "text/csv",
            "tsv": "text/tab-separated-values",
            "log": "text/plain",
            "sh": "application/x-sh",
            "bash": "application/x-sh",
            "py": "text/x-python",
            "js": "application/javascript",
            "mjs": "application/javascript",
            "ts": "application/typescript",
            "jsx": "text/jsx",
            "tsx": "text/tsx",
            "css": "text/css",
            "scss": "text/scss",
            "less": "text/less",
            "sass": "text/sass",
            "styl": "text/stylus",
            "vue": "text/vue",
            "svelte": "text/svelte",

            # Documents
            "pdf": "application/pdf",
            "doc": "application/msword",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xls": "application/vnd.ms-excel",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "ppt": "application/vnd.ms-powerpoint",
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "odt": "application/vnd.oasis.opendocument.text",
            "ods": "application/vnd.oasis.opendocument.spreadsheet",
            "odp": "application/vnd.oasis.opendocument.presentation",
            "rtf": "application/rtf",

            # Images
            "png": "image/png",
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "gif": "image/gif",
            "svg": "image/svg+xml",
            "webp": "image/webp",
            "bmp": "image/bmp",
            "ico": "image/x-icon",
            "tiff": "image/tiff",
            "tif": "image/tiff",

            # Audio
            "mp3": "audio/mpeg",
            "wav": "audio/wav",
            "ogg": "audio/ogg",
            "flac": "audio/flac",
            "m4a": "audio/mp4",

            # Video
            "mp4": "video/mp4",
            "avi": "video/x-msvideo",
            "mov": "video/quicktime",
            "wmv": "video/x-ms-wmv",
            "flv": "video/x-flv",
            "webm": "video/webm",
            "mkv": "video/x-matroska",

            # Archives
            "zip": "application/zip",
            "rar": "application/x-rar-compressed",
            "7z": "application/x-7z-compressed",
            "tar": "application/x-tar",
            "gz": "application/gzip",
            "bz2": "application/x-bzip2",

            # Code files
            "go": "text/x-go",
            "rs": "text/x-rust",
            "java": "text/x-java",
            "c": "text/x-c",
            "cpp": "text/x-c++",
            "h": "text/x-c",
            "hpp": "text/x-c++",
            "rb": "text/x-ruby",
            "php": "text/x-php",
            "pl": "text/x-perl",
            "pm": "text/x-perl",
            "sql": "text/x-sql",
            "r": "text/x-r",
            "swift": "text/x-swift",
            "kt": "text/x-kotlin",
            "scala": "text/x-scala",
            "dart": "text/x-dart",
            "lua": "text/x-lua",
            "rkt": "text/x-racket",
            "clj": "text/x-clojure",

            # Config files
            "ini": "text/plain",
            "cfg": "text/plain",
            "conf": "text/plain",
            "properties": "text/plain",
            "env": "text/plain",
            "toml": "application/toml",
            "yaml": "application/yaml",
            "yml": "application/yaml",
        }

        detected_type = content_types.get(extension, "application/octet-stream")

        # If content is provided, try to detect from content
        if content and len(content) > 0:
            # Check if content is likely text
            try:
                # Try to decode as UTF-8
                content.decode('utf-8')
                # If successful and we have a binary fallback, use text/plain
                if detected_type == "application/octet-stream":
                    detected_type = "text/plain"
            except UnicodeDecodeError:
                # Not valid UTF-8, keep the detected type
                pass

        return detected_type

    def _generate_blob_name(self, file_name: str, custom_prefix: Optional[str] = None) -> str:
        """
        Generate a unique blob name with timestamp and UUID.

        Args:
            file_name: Original file name
            custom_prefix: Optional custom prefix (overrides default)

        Returns:
            Unique blob name
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        prefix = custom_prefix or self.prefix

        # Clean the file name
        clean_file_name = file_name.replace(" ", "_").replace("/", "_")

        # Ensure prefix ends with /
        if prefix and not prefix.endswith("/"):
            prefix += "/"

        return f"{prefix}{timestamp}_{unique_id}_{clean_file_name}"

    @retry.Retry(
        predicate=retry.if_exception_type(
            (exceptions.ServiceUnavailable, exceptions.TooManyRequests, ConnectionError)
        ),
        initial=1.0,
        maximum=30.0,
        multiplier=2.0,
        timeout=300.0,
    )
    def upload_content(
        self,
        content: bytes,
        file_name: str,
        source_url: str,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        custom_prefix: Optional[str] = None,
        chunk_size: Optional[int] = None,
    ) -> str:
        """
        Upload content to Cloud Storage with retry logic.

        Args:
            content: The file content as bytes
            file_name: Name of the file
            source_url: Original source URL
            content_type: MIME type of the content (auto-detected if not provided)
            metadata: Additional metadata
            custom_prefix: Optional custom prefix (overrides default)
            chunk_size: Size of chunks for upload (default: None, uses GCS default)

        Returns:
            The GCS URI of the uploaded file
        """
        if not self.bucket_name or not self.bucket:
            logger.warning("Storage bucket not configured, skipping upload")
            return ""

        try:
            # Ensure bucket exists before upload
            if not self.ensure_bucket_exists():
                logger.error("Bucket does not exist and could not be created")
                return ""

            # Detect content type if not provided
            if not content_type:
                content_type = self._detect_content_type(file_name, content)
                logger.debug(f"Auto-detected content type: {content_type} for file: {file_name}")

            # Generate a unique blob name
            blob_name = self._generate_blob_name(file_name, custom_prefix)

            logger.debug(
                f"Uploading to Cloud Storage",
                extra={
                    "blob_name": blob_name,
                    "content_length": len(content),
                    "content_type": content_type,
                    "file_name": file_name,
                }
            )

            # Create blob
            blob = self.bucket.blob(blob_name)

            # Set content type - important for display
            blob.content_type = content_type

            # For text files, set content encoding and disposition for better display
            if content_type and content_type.startswith("text/"):
                blob.content_encoding = "utf-8"
                blob.content_disposition = f'inline; filename="{file_name}"'

            # Set metadata
            blob_metadata = {
                "source_url": source_url,
                "file_name": file_name,
                "upload_timestamp": datetime.now().isoformat(),
                "content_type": content_type,
                "content_size": str(len(content)),
            }
            if metadata:
                blob_metadata.update(metadata)
            blob.metadata = blob_metadata

            # Upload content with chunk size if specified
            if chunk_size:
                blob.chunk_size = chunk_size

            # Upload with retry
            blob.upload_from_string(
                content,
                content_type=content_type,
                retry=retry.Retry(
                    predicate=retry.if_exception_type(
                        (exceptions.ServiceUnavailable, exceptions.TooManyRequests)
                    ),
                    initial=1.0,
                    maximum=30.0,
                    multiplier=2.0,
                )
            )

            # Get the GCS URI
            gcs_uri = f"gs://{self.bucket_name}/{blob_name}"

            logger.info(
                f"Uploaded content to Cloud Storage",
                extra={
                    "gcs_uri": gcs_uri,
                    "file_name": file_name,
                    "content_length": len(content),
                    "content_type": content_type,
                    "metadata_keys": list(blob_metadata.keys()),
                }
            )

            return gcs_uri

        except Forbidden as exc:
            logger.error(f"Permission denied uploading to Cloud Storage: {exc}")
            return ""
        except Conflict as exc:
            logger.error(f"Conflict while uploading to Cloud Storage (blob may already exist): {exc}")
            return ""
        except Exception as exc:
            logger.error(f"Failed to upload to Cloud Storage: {exc}")
            return ""

    @retry.Retry(
        predicate=retry.if_exception_type(
            (exceptions.ServiceUnavailable, exceptions.TooManyRequests, ConnectionError)
        ),
        initial=1.0,
        maximum=30.0,
        multiplier=2.0,
        timeout=300.0,
    )
    def upload_from_file(
        self,
        file_path: str,
        destination_name: Optional[str] = None,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        custom_prefix: Optional[str] = None,
    ) -> str:
        """
        Upload a file from the local filesystem to Cloud Storage.

        Args:
            file_path: Local path to the file
            destination_name: Optional destination name (defaults to file name)
            content_type: Optional MIME type (auto-detected if not provided)
            metadata: Additional metadata
            custom_prefix: Optional custom prefix

        Returns:
            The GCS URI of the uploaded file
        """
        if not os.path.exists(file_path):
            logger.error(f"File not found: {file_path}")
            return ""

        try:
            # Read file content
            with open(file_path, "rb") as f:
                content = f.read()

            # Get file name
            file_name = destination_name or os.path.basename(file_path)

            # Detect content type if not provided
            if not content_type:
                # Try to detect from file extension
                content_type = self._detect_content_type(file_name, content)

            # Upload content
            return self.upload_content(
                content=content,
                file_name=file_name,
                source_url=f"file://{file_path}",
                content_type=content_type,
                metadata=metadata,
                custom_prefix=custom_prefix,
            )

        except Exception as exc:
            logger.error(f"Failed to upload from file {file_path}: {exc}")
            return ""

    @retry.Retry(
        predicate=retry.if_exception_type(
            (exceptions.ServiceUnavailable, exceptions.TooManyRequests, ConnectionError)
        ),
        initial=1.0,
        maximum=30.0,
        multiplier=2.0,
        timeout=300.0,
    )
    def download_content(self, gcs_uri: str) -> Optional[bytes]:
        """
        Download content from Cloud Storage with retry logic.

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

            # Check if blob exists
            if not blob.exists():
                logger.warning(f"Blob not found: {gcs_uri}")
                return None

            # Download with retry
            content = blob.download_as_bytes(
                retry=retry.Retry(
                    predicate=retry.if_exception_type(
                        (exceptions.ServiceUnavailable, exceptions.TooManyRequests)
                    ),
                    initial=1.0,
                    maximum=30.0,
                    multiplier=2.0,
                )
            )

            logger.debug(
                f"Downloaded content from Cloud Storage",
                extra={"gcs_uri": gcs_uri, "size": len(content)}
            )
            return content

        except NotFound:
            logger.warning(f"Content not found in Cloud Storage: {gcs_uri}")
            return None
        except Forbidden:
            logger.error(f"Permission denied accessing: {gcs_uri}")
            return None
        except Exception as exc:
            logger.error(f"Failed to download from Cloud Storage: {exc}")
            return None

    @retry.Retry(
        predicate=retry.if_exception_type(
            (exceptions.ServiceUnavailable, exceptions.TooManyRequests, ConnectionError)
        ),
        initial=1.0,
        maximum=30.0,
        multiplier=2.0,
        timeout=300.0,
    )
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

            # Check if blob exists
            if not blob.exists():
                logger.warning(f"Blob not found: {gcs_uri}")
                return True

            blob.delete(
                retry=retry.Retry(
                    predicate=retry.if_exception_type(
                        (exceptions.ServiceUnavailable, exceptions.TooManyRequests)
                    ),
                    initial=1.0,
                    maximum=30.0,
                    multiplier=2.0,
                )
            )

            logger.debug(f"Deleted content from Cloud Storage: {gcs_uri}")
            return True

        except NotFound:
            logger.warning(f"Content not found in Cloud Storage: {gcs_uri}")
            return True
        except Forbidden:
            logger.error(f"Permission denied deleting: {gcs_uri}")
            return False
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

            # Check if blob exists
            if not blob.exists():
                logger.warning(f"Blob not found: {gcs_uri}")
                return None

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
                "etag": blob.etag,
                "generation": blob.generation,
            }

        except NotFound:
            logger.warning(f"Content not found: {gcs_uri}")
            return None
        except Exception as exc:
            logger.error(f"Failed to get metadata: {exc}")
            return None

    def list_files(
        self,
        prefix: Optional[str] = None,
        max_results: int = 100,
        include_metadata: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        List files in the bucket.

        Args:
            prefix: Optional prefix to filter
            max_results: Maximum number of results
            include_metadata: Whether to include full metadata

        Returns:
            List of file metadata
        """
        if not self.bucket:
            return []

        try:
            prefix_to_use = prefix or self.prefix
            blobs = self.bucket.list_blobs(
                prefix=prefix_to_use,
                max_results=max_results,
                fields="items(name,size,contentType,metadata,updated,created)",
            )

            files = []
            for blob in blobs:
                file_info = {
                    "name": blob.name,
                    "size": blob.size,
                    "content_type": blob.content_type,
                    "updated": blob.updated,
                    "uri": f"gs://{self.bucket_name}/{blob.name}",
                }
                if include_metadata:
                    file_info["metadata"] = blob.metadata
                files.append(file_info)
            return files

        except Exception as exc:
            logger.error(f"Failed to list files: {exc}")
            return []

    def move_blob(self, source_uri: str, destination_uri: str) -> bool:
        """
        Move a blob from one location to another (copy + delete).

        Args:
            source_uri: Source GCS URI
            destination_uri: Destination GCS URI

        Returns:
            True if moved successfully, False otherwise
        """
        try:
            # Parse URIs
            if not source_uri.startswith("gs://") or not destination_uri.startswith("gs://"):
                raise ValueError("Invalid GCS URI format")

            # Source
            src_path = source_uri[5:]
            src_bucket_name, src_blob_name = src_path.split("/", 1)
            src_bucket = self.client.bucket(src_bucket_name)
            src_blob = src_bucket.blob(src_blob_name)

            # Destination
            dst_path = destination_uri[5:]
            dst_bucket_name, dst_blob_name = dst_path.split("/", 1)
            dst_bucket = self.client.bucket(dst_bucket_name)
            dst_blob = dst_bucket.blob(dst_blob_name)

            # Copy blob
            src_blob.copy_to(dst_blob)

            # Delete source
            src_blob.delete()

            logger.debug(f"Moved blob: {source_uri} -> {destination_uri}")
            return True

        except Exception as exc:
            logger.error(f"Failed to move blob: {exc}")
            return False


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
    """
    Get content type from file extension.
    Deprecated: Use CloudStorageClient._detect_content_type() instead.
    """
    import mimetypes

    # Try to guess from mimetypes first
    content_type, _ = mimetypes.guess_type(file_name)
    if content_type:
        return content_type

    # Fallback to manual mapping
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
        "json": "application/json",
        "yaml": "application/yaml",
        "yml": "application/yaml",
        "toml": "application/toml",
    }
    return content_types.get(extension, "application/octet-stream")


def is_text_file(content_type: str) -> bool:
    """Check if a content type is text-based."""
    text_types = [
        "text/", "application/json", "application/xml",
        "application/javascript", "text/css", "application/yaml",
        "application/toml", "application/x-yaml",
    ]
    content_type_lower = content_type.lower()
    return any(content_type_lower.startswith(t) for t in text_types)


def is_image_file(content_type: str) -> bool:
    """Check if a content type is an image."""
    image_types = ["image/"]
    content_type_lower = content_type.lower()
    return any(content_type_lower.startswith(t) for t in image_types)


def is_large_file(content_length: int, threshold_mb: int = 1) -> bool:
    """Check if a file is large based on the threshold."""
    size_mb = content_length / (1024 * 1024)
    return size_mb >= threshold_mb


def get_file_size_mb(content_length: int) -> float:
    """Get file size in MB."""
    return content_length / (1024 * 1024)