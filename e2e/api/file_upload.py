"""API endpoints for uploading files to Cloud Storage."""

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse

from e2e.config.settings import settings
from e2e.model.file_upload_models import (
    FileUploadRequest,
    FileUploadResponse,
    FileProcessingJobResponse,
    FileListResponse,
    FileDeleteResponse,
)
from e2e.service.file_processing_service import FileProcessingService
from e2e.util.cloud_storage_utils import (
    CloudStorageClient,
    get_content_type_from_extension,
    get_file_name_from_url,
)
from e2e.util.logging_utils import ensure_request_id, get_logger, set_request_id

router = APIRouter()
logger = get_logger("web_crawl_service.api.upload")

# Initialize clients
gcs_client = CloudStorageClient()
file_processor = FileProcessingService()

# In-memory job store for file processing
_file_job_store: dict[str, dict] = {}
_file_job_lock = asyncio.Lock()


@router.post(
    "/upload",
    response_model=FileUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a file for processing",
    description="Upload a file (PDF, CSV, JSON, HTML, etc.) to Cloud Storage for processing.",
    tags=["File Upload"]
)
async def upload_file(
    request: Request,
    file: UploadFile = File(..., description="The file to upload"),
    source_url: Optional[str] = Form(None, description="Source URL of the file"),
    section_name: Optional[str] = Form(None, description="Section name"),
    sub_section_name: Optional[str] = Form(None, description="Sub-section name"),
    user: str = Form("system", description="User who uploaded the file"),
    process_immediately: bool = Form(True, description="Process immediately or just store"),
) -> JSONResponse:
    """
    Upload a file to Cloud Storage.

    The file will be processed (chunked, embedded, and stored in BigQuery)
    if process_immediately is True.
    """
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)

    logger.info(
        "File upload request received",
        extra={
            "file_name": file.filename,
            "content_type": file.content_type,
            "source_url": source_url,
            "user": user,
            "request_id": request_id,
        }
    )

    try:
        # Ensure bucket exists (already called in __init__, but safe to call again)
        gcs_client.ensure_bucket_exists()

        # Read file content
        content = await file.read()
        file_size_mb = len(content) / (1024 * 1024)

        # Validate file size
        if file_size_mb > settings.max_file_size_mb:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File too large: {file_size_mb:.2f}MB. Max size: {settings.max_file_size_mb}MB"
            )

        # IMPORTANT: Let the CloudStorageClient auto-detect content type
        # Do NOT override with file.content_type or get_content_type_from_extension
        # Pass None to let the client detect from file name and content
        content_type = None  # Let client auto-detect

        # Prepare metadata
        metadata = {
            "source_url": source_url or "manual_upload",
            "section_name": section_name or "",
            "sub_section_name": sub_section_name or "",
            "user": user,
            "upload_timestamp": datetime.now(timezone.utc).isoformat(),
            "file_name": file.filename,
            # Don't set content_type in metadata - let it be detected
        }

        # Upload to Cloud Storage - let client detect content type
        gcs_uri = gcs_client.upload_content(
            content=content,
            file_name=file.filename,
            source_url=source_url or "manual_upload",
            content_type=None,  # Auto-detect
            metadata=metadata,
        )

        if not gcs_uri:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to upload file to Cloud Storage"
            )

        logger.info(
            "File uploaded to Cloud Storage",
            extra={
                "gcs_uri": gcs_uri,
                "file_name": file.filename,
                "file_size_mb": file_size_mb,
                "request_id": request_id,
            }
        )

        # Process immediately if requested
        processed = False
        job_id = None

        if process_immediately:
            job_id = str(uuid.uuid4())

            # Store job in memory
            async with _file_job_lock:
                _file_job_store[job_id] = {
                    "job_id": job_id,
                    "status": "pending",
                    "message": "File processing job created",
                    "gcs_uri": gcs_uri,
                    "file_name": file.filename,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "started_at": None,
                    "completed_at": None,
                    "inserted_rows": None,
                    "total_chunks_created": None,
                    "error_details": None,
                    "request_id": request_id,
                }

            # Create background task for processing
            asyncio.create_task(
                _process_file_job(
                    job_id=job_id,
                    gcs_uri=gcs_uri,
                    metadata=metadata,
                    request_id=request_id,
                )
            )
            processed = True

        response = FileUploadResponse(
            status="accepted" if process_immediately else "stored",
            message="File uploaded successfully" + (" and queued for processing" if processed else ""),
            gcs_uri=gcs_uri,
            file_name=file.filename,
            file_size_mb=round(file_size_mb, 2),
            processed=processed,
            job_id=job_id,
            request_id=request_id,
        )

        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=response.model_dump(),
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("File upload failed", extra={"error": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Upload failed: {str(exc)}"
        )


@router.get(
    "/files",
    response_model=FileListResponse,
    summary="List uploaded files",
    description="List files in Cloud Storage.",
    tags=["File Upload"]
)
async def list_files(
    request: Request,
    limit: int = 100,
) -> FileListResponse:
    """List files in Cloud Storage."""
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)

    try:
        files = gcs_client.list_files(max_results=limit)

        return FileListResponse(
            status="success",
            count=len(files),
            files=files,
            request_id=request_id,
        )

    except Exception as exc:
        logger.exception("Failed to list files", extra={"error": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list files: {str(exc)}"
        )


@router.get(
    "/files/status/{job_id}",
    response_model=FileProcessingJobResponse,
    summary="Get file processing job status",
    description="Get the status of a file processing job.",
    tags=["File Upload"]
)
async def get_processing_status(
    request: Request,
    job_id: str,
) -> FileProcessingJobResponse:
    """Get the status of a file processing job."""
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)

    async with _file_job_lock:
        if job_id not in _file_job_store:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Job with ID {job_id} not found",
            )
        job_data = _file_job_store[job_id].copy()

    # Convert string timestamps to datetime
    created_at = datetime.fromisoformat(job_data["created_at"])
    started_at = None
    completed_at = None

    if job_data.get("started_at"):
        started_at = datetime.fromisoformat(job_data["started_at"])
    if job_data.get("completed_at"):
        completed_at = datetime.fromisoformat(job_data["completed_at"])

    return FileProcessingJobResponse(
        job_id=job_data["job_id"],
        status=job_data["status"],
        message=job_data["message"],
        gcs_uri=job_data["gcs_uri"],
        file_name=job_data["file_name"],
        inserted_rows=job_data.get("inserted_rows"),
        total_chunks_created=job_data.get("total_chunks_created"),
        error_details=job_data.get("error_details"),
        created_at=created_at,
        started_at=started_at,
        completed_at=completed_at,
        request_id=job_data["request_id"],
    )


@router.delete(
    "/files/{gcs_uri:path}",
    response_model=FileDeleteResponse,
    summary="Delete a file",
    description="Delete a file from Cloud Storage.",
    tags=["File Upload"]
)
async def delete_file(
    request: Request,
    gcs_uri: str,
) -> FileDeleteResponse:
    """Delete a file from Cloud Storage."""
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)

    try:
        # Ensure URI starts with gs://
        if not gcs_uri.startswith("gs://"):
            gcs_uri = f"gs://{settings.storage_bucket}/{gcs_uri}"

        success = gcs_client.delete_content(gcs_uri)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"File not found: {gcs_uri}"
            )

        return FileDeleteResponse(
            status="success",
            message=f"File deleted successfully",
            gcs_uri=gcs_uri,
            request_id=request_id,
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete file", extra={"error": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete file: {str(exc)}"
        )


async def _process_file_job(job_id: str, gcs_uri: str, metadata: dict, request_id: str) -> None:
    """
    Background task to process a file.
    """
    logger.info(
        "Processing file job",
        extra={"job_id": job_id, "gcs_uri": gcs_uri, "request_id": request_id}
    )

    try:
        # Update job status to processing
        async with _file_job_lock:
            _file_job_store[job_id]["status"] = "processing"
            _file_job_store[job_id]["message"] = "Processing file..."
            _file_job_store[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()

        # Process the file
        result = await asyncio.to_thread(
            file_processor.process_file,
            gcs_uri,
            metadata
        )

        # Update job status
        async with _file_job_lock:
            _file_job_store[job_id]["status"] = "completed"
            _file_job_store[job_id]["message"] = "File processed successfully"
            _file_job_store[job_id]["inserted_rows"] = result.get("inserted_rows", 0)
            _file_job_store[job_id]["total_chunks_created"] = result.get("total_chunks", 0)
            _file_job_store[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()

        logger.info(
            "File processing job completed",
            extra={
                "job_id": job_id,
                "result": result,
                "request_id": request_id,
            }
        )

    except Exception as exc:
        error_message = str(exc)
        logger.exception(
            "File processing job failed",
            extra={"job_id": job_id, "error": error_message, "request_id": request_id}
        )

        async with _file_job_lock:
            _file_job_store[job_id]["status"] = "failed"
            _file_job_store[job_id]["message"] = f"Processing failed: {error_message}"
            _file_job_store[job_id]["error_details"] = error_message
            _file_job_store[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()