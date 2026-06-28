"""Request and response models for index operations."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class CreateIndexRequest(BaseModel):
    """Request model for creating a vector index."""
    
    index_type: Literal["TREE_AH", "IVF"] = Field(
        default="TREE_AH",
        description="Type of vector index to create. TREE_AH is recommended for >5000 rows, IVF for 1000-5000 rows."
    )
    force: bool = Field(
        default=False,
        description="Force index creation even if minimum row requirements are not met (use with caution)."
    )


class IndexStatusResponse(BaseModel):
    """Response model for index status."""
    
    status: str = Field(description="Status of the index operation")
    message: str = Field(description="Detailed message about the operation")
    row_count: Optional[int] = Field(
        default=None,
        description="Number of rows with embeddings in the table"
    )
    index_details: Optional[dict] = Field(
        default=None,
        description="Detailed information about the index if it exists"
    )
    min_rows_required: Optional[int] = Field(
        default=None,
        description="Minimum rows required for the current index type"
    )
    recommended_index_type: Optional[str] = Field(
        default=None,
        description="Recommended index type based on current row count"
    )


class IndexOperationResponse(BaseModel):
    """Response model for index create/delete operations."""
    
    status: str = Field(description="Status of the operation (success, error, already_exists, not_exists)")
    message: str = Field(description="Detailed message about the operation")
    index_type: Optional[str] = Field(
        default=None,
        description="Type of index that was created (if applicable)"
    )
    row_count: Optional[int] = Field(
        default=None,
        description="Number of rows with embeddings (if applicable)"
    )


class IndexStatusSummaryResponse(BaseModel):
    """Simplified response for index status."""
    
    exists: bool = Field(description="Whether the vector index exists")
    has_embeddings: bool = Field(description="Whether the table contains embedding data")
    row_count_with_embeddings: int = Field(description="Number of rows with embeddings")
    index_details: Optional[dict] = Field(
        default=None,
        description="Detailed information about the index if it exists"
    )
    index_type: Optional[str] = Field(
        default=None,
        description="Type of the existing index"
    )
    recommendations: Optional[list[str]] = Field(
        default=None,
        description="Recommendations for index creation or optimization"
    )