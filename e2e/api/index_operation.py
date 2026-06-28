"""API endpoints for managing vector index operations."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from e2e.bigquery.big_query import BigQueryClient
from e2e.model.index_models import (
    CreateIndexRequest,
    IndexOperationResponse,
    IndexStatusResponse,
    IndexStatusSummaryResponse,
)
from e2e.util.logging_utils import ensure_request_id, get_logger, set_request_id

router = APIRouter()
logger = get_logger("web_crawl_service.api.index")

# Initialize BigQuery client
try:
    bq_client = BigQueryClient()
except Exception as exc:
    logger.error("Failed to initialize BigQuery client", extra={"error": str(exc)})
    bq_client = None


@router.get(
    "/index-status",
    response_model=IndexStatusResponse,
    summary="Get vector index status",
    description="Get detailed status of the vector index on the web_crawl_data table.",
    tags=["Index Management"]
)
def get_index_status(request: Request) -> IndexStatusResponse:
    """Get the current status of the vector index."""
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)
    
    logger.info("Getting vector index status", extra={"request_id": request_id})
    
    if bq_client is None:
        raise HTTPException(
            status_code=503,
            detail="BigQuery client is not initialized. Check the logs for errors."
        )
    
    try:
        status = bq_client.get_index_status()
        return IndexStatusResponse(**status)
    except Exception as exc:
        logger.exception("Failed to get index status", extra={"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"Failed to get index status: {str(exc)}") from exc


@router.post(
    "/create-index",
    response_model=IndexOperationResponse,
    summary="Create vector index",
    description="Create a vector index on the embedding column of the web_crawl_data table.",
    tags=["Index Management"]
)
def create_index(
    request: Request,
    payload: Optional[CreateIndexRequest] = None
) -> IndexOperationResponse:
    """
    Create a vector index on the embedding column.
    
    - **TREE_AH**: Recommended for tables with >5000 rows. Uses ScaNN algorithm for fast approximate search.
    - **IVF**: Inverted File index, suitable for 1000-5000 rows.
    """
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)
    
    if payload is None:
        payload = CreateIndexRequest()
    
    logger.info(
        "Creating vector index",
        extra={
            "request_id": request_id,
            "index_type": payload.index_type,
            "force": payload.force
        }
    )
    
    if bq_client is None:
        raise HTTPException(
            status_code=503,
            detail="BigQuery client is not initialized. Check the logs for errors."
        )
    
    try:
        # Check if force flag is set
        if payload.force:
            logger.warning(
                "Force flag is set for index creation",
                extra={"request_id": request_id, "index_type": payload.index_type}
            )
            # We still create the index but log the warning
            # The client will still enforce minimums, but we override for testing
            result = bq_client.create_vector_index(payload.index_type)
        else:
            result = bq_client.create_vector_index(payload.index_type)
        
        if result["status"] in ["error"]:
            raise HTTPException(status_code=400, detail=result["message"])
        
        return IndexOperationResponse(**result)
        
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to create index", extra={"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"Failed to create index: {str(exc)}") from exc


@router.delete(
    "/delete-index",
    response_model=IndexOperationResponse,
    summary="Delete vector index",
    description="Delete the vector index from the web_crawl_data table.",
    tags=["Index Management"]
)
def delete_index(
    request: Request,
    confirm: bool = Query(
        default=False,
        description="Confirmation flag. Must be set to true to delete the index."
    )
) -> IndexOperationResponse:
    """
    Delete the vector index.
    
    **Warning**: This operation cannot be undone. Deleting the index will cause
    subsequent vector searches to use brute-force search, which is slower for large datasets.
    """
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)
    
    logger.info(
        "Deleting vector index",
        extra={"request_id": request_id, "confirm": confirm}
    )
    
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmation required. Set confirm=true in query parameters to delete the index."
        )
    
    if bq_client is None:
        raise HTTPException(
            status_code=503,
            detail="BigQuery client is not initialized. Check the logs for errors."
        )
    
    try:
        # Get status before deletion for logging
        status = bq_client.get_index_status()
        if status.get("status") != "exists":
            return IndexOperationResponse(
                status="not_exists",
                message="Vector index does not exist on this table"
            )
        
        result = bq_client.delete_vector_index()
        
        if result["status"] == "error":
            raise HTTPException(status_code=500, detail=result["message"])
        
        logger.info(
            "Vector index deleted successfully",
            extra={"request_id": request_id, "result": result}
        )
        
        return IndexOperationResponse(**result)
        
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete index", extra={"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"Failed to delete index: {str(exc)}") from exc


@router.get(
    "/index-summary",
    response_model=IndexStatusSummaryResponse,
    summary="Get index summary",
    description="Get a simplified summary of the index status with recommendations.",
    tags=["Index Management"]
)
def get_index_summary(request: Request) -> IndexStatusSummaryResponse:
    """
    Get a simplified summary of the index status.
    
    This endpoint provides an easy-to-understand summary of the current index state
    with actionable recommendations.
    """
    request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id") or ensure_request_id()
    set_request_id(request_id)
    
    logger.info("Getting index summary", extra={"request_id": request_id})
    
    if bq_client is None:
        raise HTTPException(
            status_code=503,
            detail="BigQuery client is not initialized. Check the logs for errors."
        )
    
    try:
        row_count = bq_client.get_row_count_with_embeddings()
        index_exists = bq_client.index_exists()
        
        recommendations = []
        index_type = None
        index_details = None
        
        if index_exists:
            status = bq_client.get_index_status()
            index_details = status.get("index_details")
            if index_details:
                index_type = index_details.get("index_type")
            
            if row_count >= 5000 and index_type == "IVF":
                recommendations.append(
                    "Consider switching to TREE_AH index for better performance with large datasets"
                )
        else:
            if row_count >= 5000:
                recommendations.append(
                    f"Table has {row_count} rows. Create a TREE_AH index for optimal performance"
                )
            elif row_count >= 1000:
                recommendations.append(
                    f"Table has {row_count} rows. Create an IVF index for better performance"
                )
            elif row_count > 0:
                recommendations.append(
                    f"Table has {row_count} rows. Continue adding data. Need at least 1000 rows for IVF or 5000 for TREE_AH"
                )
            else:
                recommendations.append(
                    "No embeddings found. Start crawling data before creating an index"
                )
        
        return IndexStatusSummaryResponse(
            exists=index_exists,
            has_embeddings=row_count > 0,
            row_count_with_embeddings=row_count,
            index_details=index_details,
            index_type=index_type,
            recommendations=recommendations if recommendations else None
        )
        
    except Exception as exc:
        logger.exception("Failed to get index summary", extra={"error": str(exc)})
        raise HTTPException(status_code=500, detail=f"Failed to get index summary: {str(exc)}") from exc