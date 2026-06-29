"""API endpoints for crawling and ingesting website content with async support."""

import asyncio
import json
import os
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from fastapi.responses import JSONResponse

from e2e.config.settings import settings

from e2e.model.request_response import (
    CrawlRequest,
    CrawlResponse,
    CrawlStatusResponse,
)
from e2e.service.web_crawl_service import WebCrawlService
from e2e.util.logging_utils import ensure_request_id, get_logger, set_request_id

router = APIRouter()
logger = get_logger("web_crawl_service.api.crawl")

# In-memory job store with lock for thread safety
_JOB_STORE_PATH = Path(
    os.getenv("CRAWL_JOB_STORE_PATH", Path(__file__).resolve().parents[2] / "crawl_jobs.json")
)
_job_store: dict[str, dict] = {}
_job_lock = asyncio.Lock()


def _get_job_store_path() -> Path:
    """Return the path used to persist crawl job state."""
    path = Path(_JOB_STORE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_job_store_from_disk() -> None:
    """Load persisted crawl job state from disk if it exists."""
    global _job_store

    try:
        path = _get_job_store_path()
        if not path.exists():
            return

        with path.open("r", encoding="utf-8") as handle:
            loaded_store = json.load(handle)

        if isinstance(loaded_store, dict):
            _job_store = {
                job_id: job_data
                for job_id, job_data in loaded_store.items()
                if isinstance(job_data, dict)
            }
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.warning(
            "Failed to load persisted crawl jobs",
            extra={"path": str(_get_job_store_path()), "error": str(exc)},
        )


def _persist_job_store() -> None:
    """Persist crawl job state to disk for recovery after restarts."""
    try:
        path = _get_job_store_path()
        temp_path = path.with_suffix(path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(_job_store, handle, indent=2, sort_keys=True)
        temp_path.replace(path)
    except Exception as exc:
        logger.warning(
            "Failed to persist crawl jobs",
            extra={"path": str(_get_job_store_path()), "error": str(exc)},
        )


_load_job_store_from_disk()


@router.post(
    "/crawl",
    response_model=CrawlResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Initiate asynchronous website crawl",
    description="Crawls a website starting from the provided URL, extracts text content, chunks it, generates embeddings, and stores the data in BigQuery. This is an asynchronous operation that returns a job ID for status tracking.",
    tags=["Web Crawl"]
)
async def crawl_website(
        request: Request,
        payload: CrawlRequest,
        background_tasks: BackgroundTasks,
) -> JSONResponse:
    """
    Initiate a crawl operation asynchronously.
    """
    incoming_request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id")
    request_id = incoming_request_id or ensure_request_id()
    set_request_id(request_id)

    # Generate unique job ID
    job_id = str(uuid.uuid4())

    # Get base URL for status endpoint
    base_url = str(request.base_url).rstrip("/")
    status_url = f"{base_url}/api/web/crawl/status/{job_id}"

    # Convert payload to dict with proper serialization
    payload_dict = payload.model_dump()
    # Convert HttpUrl to string for JSON serialization
    if "website_url" in payload_dict:
        payload_dict["website_url"] = str(payload_dict["website_url"])

    # Store job information with thread-safe lock
    async with _job_lock:
        _job_store[job_id] = {
            "job_id": job_id,
            "status": "pending",
            "message": "Crawl job created and queued",
            "website_url": str(payload.website_url),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "started_at": None,
            "completed_at": None,
            "inserted_rows": None,
            "total_pages_crawled": None,
            "total_chunks_created": None,
            "error_details": None,
            "request_id": request_id,
            "payload": payload_dict,  # Use the serialized dict
        }
        _persist_job_store()

    logger.info(
        "Crawl job created",
        extra={
            "job_id": job_id,
            "website_url": str(payload.website_url),
            "user": payload.user,
            "request_id": request_id,
            "concurrency": settings.max_parallel_crawling,
            "allowed_domains": payload.allowed_domains,
            "allowed_paths": payload.allowed_paths,
            "allowed_languages": payload.allowed_languages,
            "max_links": payload.max_links or settings.max_links,
        }
    )

    # Add background task for crawling
    background_tasks.add_task(
        _process_crawl_job,
        job_id=job_id,
        request_id=request_id,
    )

    # Return 202 Accepted with job details
    response = CrawlResponse(
        status="accepted",
        message="Crawl job accepted and queued for processing",
        job_id=job_id,
        website_url=str(payload.website_url),
        status_url=status_url,
        request_id=request_id,
    )

    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content=response.model_dump(),
    )


@router.get(
    "/crawl/status/{job_id}",
    response_model=CrawlStatusResponse,
    summary="Get crawl job status",
    description="Get the status of a previously initiated crawl job.",
    tags=["Web Crawl"]
)
async def get_crawl_status(
        request: Request,
        job_id: str,
) -> CrawlStatusResponse:
    """
    Get the current status of a crawl job.
    """
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)

    logger.info("Checking crawl job status", extra={"job_id": job_id, "request_id": request_id})

    async with _job_lock:
        _load_job_store_from_disk()
        if job_id not in _job_store:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Job with ID {job_id} not found",
            )
        job_data = _job_store[job_id].copy()

    # Convert string timestamps to datetime objects if present
    created_at = datetime.fromisoformat(job_data["created_at"])
    started_at = None
    completed_at = None

    if job_data.get("started_at"):
        started_at = datetime.fromisoformat(job_data["started_at"])
    if job_data.get("completed_at"):
        completed_at = datetime.fromisoformat(job_data["completed_at"])

    return CrawlStatusResponse(
        job_id=job_data["job_id"],
        status=job_data["status"],
        message=job_data["message"],
        website_url=job_data["website_url"],
        inserted_rows=job_data.get("inserted_rows"),
        total_pages_crawled=job_data.get("total_pages_crawled"),
        total_chunks_created=job_data.get("total_chunks_created"),
        error_details=job_data.get("error_details"),
        created_at=created_at,
        started_at=started_at,
        completed_at=completed_at,
        request_id=job_data["request_id"],
    )


async def _process_crawl_job(job_id: str, request_id: str) -> None:
    """
    Background task to process the crawl job asynchronously.
    """
    logger.info("Processing crawl job", extra={"job_id": job_id, "request_id": request_id})

    try:
        # Update job status to processing
        async with _job_lock:
            _job_store[job_id]["status"] = "processing"
            _job_store[job_id]["message"] = "Crawling in progress..."
            _job_store[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()
            _persist_job_store()

        # Get the stored payload
        payload_data = _job_store[job_id]["payload"]

        # Recreate CrawlRequest object from stored data
        payload = CrawlRequest(
            website_url=payload_data["website_url"],
            depth=payload_data.get("depth", 5),
            chunk_size=payload_data.get("chunk_size", 1000),
            chunk_overlap=payload_data.get("chunk_overlap", 200),
            user=payload_data.get("user", "system"),
            allowed_domains=payload_data.get("allowed_domains"),
            allowed_paths=payload_data.get("allowed_paths"),
            allowed_languages=payload_data.get("allowed_languages"),
            max_links=payload_data.get("max_links"),
        )

        # Create service instance and execute crawl
        async with WebCrawlService() as service:
            stats = await service.crawl_website(payload)

        # Update job status to completed
        async with _job_lock:
            _job_store[job_id]["status"] = "completed"
            _job_store[job_id]["message"] = "Crawl completed successfully"
            _job_store[job_id]["inserted_rows"] = stats.get("total_rows_inserted", 0)
            _job_store[job_id]["total_pages_crawled"] = stats.get("total_pages_processed", 0)
            _job_store[job_id]["total_chunks_created"] = stats.get("total_chunks_created", 0)
            _job_store[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
            _persist_job_store()

        logger.info(
            "Crawl job completed successfully",
            extra={
                "job_id": job_id,
                "stats": stats,
                "request_id": request_id,
            }
        )

    except asyncio.CancelledError:
        logger.warning(
            "Crawl job was cancelled",
            extra={"job_id": job_id, "request_id": request_id}
        )
        async with _job_lock:
            _job_store[job_id]["status"] = "failed"
            _job_store[job_id]["message"] = "Job was cancelled"
            _job_store[job_id]["error_details"] = "Job cancelled by system"
            _job_store[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
            _persist_job_store()
        raise

    except Exception as exc:
        error_message = str(exc)
        error_traceback = traceback.format_exc()
        logger.exception(
            "Crawl job failed",
            extra={
                "job_id": job_id,
                "request_id": request_id,
                "error": error_message,
                "traceback": error_traceback
            }
        )

        async with _job_lock:
            _job_store[job_id]["status"] = "failed"
            _job_store[job_id]["message"] = f"Crawl failed: {error_message}"
            _job_store[job_id]["error_details"] = error_message
            _job_store[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
            _persist_job_store()