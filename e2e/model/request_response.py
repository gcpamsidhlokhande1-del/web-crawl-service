"""Pydantic models for crawl and query request/response payloads."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, HttpUrl, field_validator


class CrawlRequest(BaseModel):
    """Request model for initiating a crawl operation."""

    website_url: HttpUrl
    depth: int = 5
    chunk_size: int = 1000
    chunk_overlap: int = 200
    user: str = "system"
    allowed_domains: Optional[List[str]] = None  # List of allowed domains to crawl
    allowed_paths: Optional[List[str]] = None  # List of allowed URL paths (prefix match)
    allowed_languages: Optional[List[str]] = None  # Languages to crawl (if None, uses default from .env)
    max_links: Optional[int] = None  # Override the default max_links

    @field_validator('allowed_languages', mode='before')
    @classmethod
    def validate_languages(cls, v):
        """Validate and normalize language codes."""
        if v is None:
            return None
        if isinstance(v, str):
            v = [v]
        # Convert to lowercase and strip whitespace
        return [lang.strip().lower() for lang in v if lang.strip()]

    @field_validator('allowed_domains', mode='before')
    @classmethod
    def validate_domains(cls, v):
        """Validate and normalize domain names."""
        if v is None:
            return None
        if isinstance(v, str):
            v = [v]
        # Clean up domain names
        cleaned = []
        for domain in v:
            domain = domain.strip().lower()
            # Remove protocol if present
            domain = domain.replace("http://", "").replace("https://", "")
            # Remove trailing slashes
            domain = domain.rstrip("/")
            if domain:
                cleaned.append(domain)
        return cleaned if cleaned else None

    @field_validator('allowed_paths', mode='before')
    @classmethod
    def validate_paths(cls, v):
        """Validate and normalize URL paths."""
        if v is None:
            return None
        if isinstance(v, str):
            v = [v]
        # Clean up paths
        cleaned = []
        for path in v:
            path = path.strip()
            # Ensure path starts with /
            if not path.startswith("/"):
                path = "/" + path
            # Remove trailing slash for consistency (except root)
            if path != "/":
                path = path.rstrip("/")
            if path:
                cleaned.append(path)
        return cleaned if cleaned else None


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
    language: str = "en"  # Language filter for query


class QueryResponse(BaseModel):
    """Response model for query results."""
    
    answer: str
    sources: list[dict]
    request_id: str