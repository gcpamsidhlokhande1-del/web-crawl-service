"""Pydantic models for crawl and query request/response payloads."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, HttpUrl


class CrawlRequest(BaseModel):
    """Request model for initiating a crawl operation."""
    
    website_url: HttpUrl
    depth: int = 5
    chunk_size: int = 1000
    chunk_overlap: int = 200
    user: str = "system"


class CrawlResponse(BaseModel):
    """Response model for crawl request (immediate response)."""
    
    status: str = "accepted"
    message: str
    job_id: str
    website_url: str
    status_url: str
    request_id: str


class CrawlStatusResponse(BaseModel):
    """Response model for checking crawl job status."""
    
    job_id: str
    status: str  # pending, processing, completed, failed
    message: str
    website_url: str
    inserted_rows: Optional[int] = None
    total_pages_crawled: Optional[int] = None
    total_chunks_created: Optional[int] = None
    error_details: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    request_id: str


class QueryRequest(BaseModel):
    """Request model for querying the crawled data."""
    
    query: str
    top_k: int = 5


class QueryResponse(BaseModel):
    """Response model for query results."""
    
    answer: str
    sources: list[dict]
    request_id: str