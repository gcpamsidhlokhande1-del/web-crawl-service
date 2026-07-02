"""FastAPI application entry point."""

import os
import sys
import uvicorn
from pathlib import Path
from typing import Any, Optional, cast

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import google.auth
from google.auth import default as google_auth_default
from google.auth.exceptions import DefaultCredentialsError

from e2e.api import file_upload, index_operation, web_crawl, web_query
from e2e.util.logging_utils import get_logger

load_dotenv(dotenv_path=Path('.env'))
logger = get_logger("web_crawl_service.app")

app = FastAPI(
    title="Web Crawl Service",
    description="Service for crawling websites, generating embeddings, and performing vector search with LLM-based question answering.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(web_crawl.router, prefix="/api/web", tags=["Web Crawl"])
app.include_router(web_query.router, prefix="/api/web", tags=["Web Query"])
app.include_router(index_operation.router, prefix="/api/index", tags=["Index Management"])
app.include_router(file_upload.router, prefix="/api/files", tags=["File Upload"])  # NEW


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "service": "Web Crawl Service",
        "version": "1.0.0",
        "docs": "/api/docs",
        "redoc": "/api/redoc"
    }


@app.get("/api/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy"}


def validate_adc() -> None:
    expected_project = os.getenv("GCP_PROJECT")
    logger.info("Validating Google ADC configuration", extra={"project": expected_project})
    try:
        _credentials, project = cast(tuple[Any, Optional[str]], google_auth_default())
        if project is None:
            logger.error("ADC validation failed: active GCP project could not be detected")
            raise DefaultCredentialsError(
                "Failed to detect an active GCP project from ADC. "
                "Run 'gcloud auth application-default login' and set the project with 'gcloud config set project <PROJECT_ID>'."
            )

        if expected_project and project != expected_project:
            logger.error(
                "ADC validation failed due to project mismatch",
                extra={"expected_project": expected_project, "active_project": project},
            )
            raise DefaultCredentialsError(
                f"ADC project mismatch: active ADC project is '{project}', but GCP_PROJECT is '{expected_project}'. "
                "Run 'gcloud config set project {expected_project}' and 'gcloud auth application-default login' to fix this."
            )
    except DefaultCredentialsError as exc:
        logger.exception("ADC validation failed: %s", exc)
        sys.exit(1)
    except Exception as exc:
        logger.exception("Unexpected error validating ADC: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    validate_adc()
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)