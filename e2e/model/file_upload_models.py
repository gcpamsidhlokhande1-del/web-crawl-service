"""Pydantic models for file upload operations."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class FileUploadRequest(BaseModel):
    """Request model for uploading a file for processing."""

    source_url: Optional[str] = Field(
        default=None,
        description="Source URL of the file"
    )
    section_name: Optional[str] = Field(
        default=None,
        description="Section name for categorization"
    )
    sub_section_name: Optional[str] = Field(
        default=None,
        description="Sub-section name for categorization"
    )
    user: str = Field(
        default="system",
        description="User who uploaded the file"
    )
    process_immediately: bool = Field(
        default=True,
        description="Process immediately after upload"
    )
    chunk_size: Optional[int] = Field(
        default=None,
        description="Override default chunk size"
    )
    chunk_overlap: Optional[int] = Field(
        default=None,
        description="Override default chunk overlap"
    )


class FileUploadResponse(BaseModel):
    """Response model for file upload."""

    status: str
    message: str
    gcs_uri: str
    file_name: str
    file_size_mb: float
    processed: bool
    job_id: Optional[str] = None
    request_id: str


class FileProcessingJobResponse(BaseModel):
    """Response model for file processing job status."""

    job_id: str
    status: str  # pending, processing, completed, failed
    message: str
    gcs_uri: str
    file_name: str
    inserted_rows: Optional[int] = None
    total_chunks_created: Optional[int] = None
    error_details: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    request_id: str


class FileListResponse(BaseModel):
    """Response model for listing files."""

    status: str
    count: int
    files: List[dict]
    request_id: str


class FileDeleteResponse(BaseModel):
    """Response model for file deletion."""

    status: str
    message: str
    gcs_uri: str
    request_id: str