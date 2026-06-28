"""BigQuery client for inserting crawl data and running vector search with batch support."""

from typing import Any, Optional

from google.cloud import bigquery
from google.cloud.exceptions import GoogleCloudError
from vertexai.language_models import TextEmbeddingModel

from e2e.config.settings import settings
from e2e.util.context_executor import ContextThreadPoolExecutor
from e2e.util.logging_utils import get_logger

logger = get_logger("web_crawl_service.bigquery")


class BigQueryClient:
    """BigQuery client for managing vector search operations with batch support."""

    def __init__(self) -> None:
        # Use settings from centralized configuration
        self.project = settings.gcp_project
        self.client = bigquery.Client(project=self.project) if self.project else bigquery.Client()
        self.dataset = settings.bq_dataset
        self.table_name = settings.bq_table
        self.table = f"{self.project}.{self.dataset}.{self.table_name}"
        self.embedding_model: Optional[TextEmbeddingModel] = None
        self.vector_index_ready = False
        self.min_rows_for_tree_ah = 5000
        self.min_rows_for_ivf = 1000

        # Batch configuration from settings
        self.batch_size = settings.batch_size
        self.max_batch_size = settings.max_batch_size
        self.embedding_batch_size = settings.embedding_batch_size

        # Thread pool for batch operations with context propagation
        self._executor = ContextThreadPoolExecutor(
            max_workers=min(settings.max_workers or 8, 8),
            thread_name_prefix="bq_worker"
        )

        # Metrics
        self._total_inserted = 0
        self._failed_batches = []
        self._retry_count = 0
        self._max_retries = settings.max_retries

        try:
            self.embedding_model = TextEmbeddingModel.from_pretrained(
                settings.embedding_model
            )
            logger.info("Embedding model loaded successfully")
        except Exception as exc:
            logger.warning("Failed to load embedding model", extra={"error": str(exc)})
            self.embedding_model = None

        logger.info(
            "Initializing BigQuery client",
            extra={
                "project": self.project,
                "dataset": self.dataset,
                "table": self.table_name,
                "batch_size": self.batch_size,
                "max_batch_size": self.max_batch_size,
                "embedding_batch_size": self.embedding_batch_size,
            }
        )
        self.ensure_table_exists()

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit with cleanup."""
        self.cleanup()

    def cleanup(self) -> None:
        """Clean up resources."""
        if self._executor:
            self._executor.shutdown(wait=True)

    def build_table_reference(self) -> str:
        """Return fully qualified table name."""
        return self.table

    def ensure_table_exists(self) -> None:
        """Create the table if it doesn't exist."""
        if not self.project or not self.dataset:
            logger.warning("Project or dataset not configured, skipping table creation")
            return

        create_table_query = f"""
        CREATE TABLE IF NOT EXISTS `{self.table}` (
            file_name STRING OPTIONS(description = "Parsed from the HTML page, PDF, CSV, etc."),
            content_text STRING OPTIONS(description = "The text chunk from the file."),
            section_name STRING OPTIONS(description = "Derived from the website's HTML structure."),
            sub_section_name STRING OPTIONS(description = "Derived from the website's HTML structure."),
            website_url STRING OPTIONS(description = "The source URL."),
            check_sum STRING OPTIONS(description = "To avoid duplicate crawling."),
            chunk_size INT64 OPTIONS(description = "Size of the text chunk."),
            chunk_overlap INT64 OPTIONS(description = "Overlap between adjacent chunks."),
            insert_user STRING OPTIONS(description = "User who initiated the crawl."),
            insert_date TIMESTAMP OPTIONS(description = "Timestamp of insertion."),
            embedding ARRAY<FLOAT64> OPTIONS(description = "The vector embedding of the content_text.")
        )
        """
        try:
            logger.debug("Ensuring BigQuery table exists", extra={"table": self.table})
            self.client.query(create_table_query).result()
            logger.info("Table ensured successfully", extra={"table": self.table})
        except Exception as exc:
            logger.error("Failed to create table", extra={"table": self.table, "error": str(exc)})
            raise

    def get_row_count_with_embeddings(self) -> int:
        """Get count of rows that have embeddings."""
        if not self.project or not self.dataset:
            return 0

        query = f"""
        SELECT COUNT(*) AS row_count
        FROM `{self.table}`
        WHERE embedding IS NOT NULL AND ARRAY_LENGTH(embedding) > 0
        """
        try:
            rows = list(self.client.query(query).result())
            return int(rows[0]["row_count"]) if rows else 0
        except Exception as exc:
            logger.warning("Failed to get row count", extra={"error": str(exc)})
            return 0

    def get_table_size(self) -> int:
        """Get total number of rows in the table."""
        if not self.project or not self.dataset:
            return 0

        query = f"SELECT COUNT(*) AS row_count FROM `{self.table}`"
        try:
            rows = list(self.client.query(query).result())
            return int(rows[0]["row_count"]) if rows else 0
        except Exception as exc:
            logger.warning("Failed to get table size", extra={"error": str(exc)})
            return 0

    def index_exists(self) -> bool:
        """Check if vector index exists."""
        if not self.project or not self.dataset:
            return False

        try:
            check_index_query = f"""
            SELECT COUNT(*) AS count
            FROM `{self.table}`.__INDEXES__
            WHERE index_name = 'idx_embeddings'
            """
            index_result = list(self.client.query(check_index_query).result())
            if index_result and int(index_result[0]["count"]) > 0:
                self.vector_index_ready = True
                return True
            return False
        except Exception as exc:
            logger.warning("Failed to check index existence", extra={"error": str(exc)})
            return False

    def get_index_status(self) -> dict[str, Any]:
        """Get detailed status of the vector index."""
        if not self.project or not self.dataset:
            return {"status": "not_configured", "message": "Project or dataset not configured"}

        try:
            # Check if index exists
            index_query = f"""
            SELECT 
                index_name,
                index_type,
                options,
                creation_time,
                last_modified_time
            FROM `{self.table}`.__INDEXES__
            WHERE index_name = 'idx_embeddings'
            """
            results = list(self.client.query(index_query).result())

            if not results:
                return {
                    "status": "not_exists",
                    "message": "Vector index does not exist",
                    "row_count": self.get_row_count_with_embeddings(),
                    "table_size": self.get_table_size(),
                }

            row_count = self.get_row_count_with_embeddings()
            return {
                "status": "exists",
                "message": "Vector index exists and is ready",
                "index_details": dict(results[0]),
                "row_count": row_count,
                "table_size": self.get_table_size(),
                "min_rows_required": self.min_rows_for_tree_ah,
            }
        except Exception as exc:
            logger.error("Failed to get index status", extra={"error": str(exc)})
            return {"status": "error", "message": str(exc)}

    def create_vector_index(self, index_type: str = "TREE_AH") -> dict[str, Any]:
        """
        Create vector index on the embedding column.

        Args:
            index_type: Either 'TREE_AH' (recommended for >5000 rows) or 'IVF' (for <5000 rows)

        Returns:
            Status dictionary with creation result
        """
        if not self.project or not self.dataset:
            return {"status": "error", "message": "Project or dataset not configured"}

        # Check if index already exists
        if self.index_exists():
            return {
                "status": "already_exists",
                "message": "Vector index already exists on this table",
                "index_type": index_type,
            }

        # Check row count
        row_count = self.get_row_count_with_embeddings()

        # Validate row count for index type
        if index_type == "TREE_AH" and row_count < self.min_rows_for_tree_ah:
            return {
                "status": "error",
                "message": f"TREE_AH index requires at least {self.min_rows_for_tree_ah} rows with embeddings. "
                           f"Current count: {row_count}. Use IVF for smaller datasets.",
                "row_count": row_count,
                "recommended_index_type": "IVF" if row_count >= self.min_rows_for_ivf else None,
            }

        if index_type == "IVF" and row_count < self.min_rows_for_ivf:
            return {
                "status": "error",
                "message": f"IVF index requires at least {self.min_rows_for_ivf} rows with embeddings. "
                           f"Current count: {row_count}.",
                "row_count": row_count,
            }

        # Create the index
        index_query = f"""
        CREATE OR REPLACE VECTOR INDEX idx_embeddings
        ON `{self.table}`(embedding)
        OPTIONS(distance_type = 'COSINE', index_type = '{index_type}')
        """

        try:
            logger.info(
                "Creating vector index",
                extra={
                    "table": self.table,
                    "index_type": index_type,
                    "row_count": row_count,
                }
            )
            job = self.client.query(index_query)
            job.result()  # Wait for completion
            self.vector_index_ready = True

            return {
                "status": "created",
                "message": f"Vector index {index_type} created successfully",
                "index_type": index_type,
                "row_count": row_count,
            }
        except Exception as exc:
            logger.error("Vector index creation failed", extra={"error": str(exc)})
            return {
                "status": "error",
                "message": f"Failed to create vector index: {str(exc)}",
                "row_count": row_count,
            }

    def delete_vector_index(self) -> dict[str, Any]:
        """Delete the vector index if it exists."""
        if not self.project or not self.dataset:
            return {"status": "error", "message": "Project or dataset not configured"}

        # Check if index exists
        if not self.index_exists():
            return {
                "status": "not_exists",
                "message": "Vector index does not exist",
            }

        # Delete the index
        delete_query = f"""
        DROP INDEX IF EXISTS idx_embeddings
        ON `{self.table}`
        """

        try:
            logger.info("Deleting vector index", extra={"table": self.table})
            job = self.client.query(delete_query)
            job.result()
            self.vector_index_ready = False

            return {
                "status": "deleted",
                "message": "Vector index deleted successfully",
            }
        except Exception as exc:
            logger.error("Vector index deletion failed", extra={"error": str(exc)})
            return {
                "status": "error",
                "message": f"Failed to delete vector index: {str(exc)}",
            }

    def insert_rows(self, rows: list[dict[str, Any]]) -> int:
        """
        Insert rows into BigQuery table with retry logic.

        Args:
            rows: List of row dictionaries to insert

        Returns:
            Number of rows successfully inserted
        """
        if not rows:
            return 0

        if not self.project or not self.dataset:
            logger.error("Project or dataset not configured for insertion")
            return 0

        # Validate batch size
        if len(rows) > self.max_batch_size:
            logger.warning(
                f"Batch size {len(rows)} exceeds max {self.max_batch_size}. "
                f"Splitting into smaller batches."
            )
            # Split into smaller batches
            total_inserted = 0
            for i in range(0, len(rows), self.max_batch_size):
                batch = rows[i:i + self.max_batch_size]
                total_inserted += self._insert_batch(batch)
            return total_inserted

        return self._insert_batch(rows)

    def _insert_batch(self, rows: list[dict[str, Any]]) -> int:
        """
        Insert a single batch of rows with retry logic.

        Args:
            rows: List of row dictionaries to insert

        Returns:
            Number of rows successfully inserted
        """
        if not rows:
            return 0

        table = self.build_table_reference()
        batch_size = len(rows)

        logger.debug(
            "Inserting batch",
            extra={
                "table": table,
                "batch_size": batch_size,
                "attempt": self._retry_count + 1,
            }
        )

        # Retry logic
        for attempt in range(self._max_retries):
            try:
                errors = self.client.insert_rows_json(table, rows)

                if errors:
                    # Log the errors
                    logger.error(
                        "BigQuery insert failed with errors",
                        extra={
                            "table": table,
                            "batch_size": batch_size,
                            "errors": errors,
                            "attempt": attempt + 1,
                        }
                    )

                    # If we have specific row errors, log them
                    error_rows = []
                    for error in errors:
                        if "row" in error:
                            error_rows.append(error["row"])

                    if error_rows:
                        logger.warning(
                            f"Errors occurred for {len(error_rows)} rows in this batch",
                            extra={"error_rows": error_rows[:5]}  # Log first 5 errors
                        )

                    # Retry only if it's a transient error
                    if self._is_retryable_error(errors):
                        self._retry_count += 1
                        wait_time = min(2 ** attempt, 32)  # Exponential backoff
                        logger.info(f"Retrying batch in {wait_time} seconds")
                        import time
                        time.sleep(wait_time)
                        continue
                    else:
                        # Non-retryable error, raise
                        raise Exception(f"Error inserting rows: {errors}")
                else:
                    # Success
                    self._total_inserted += batch_size
                    logger.debug(
                        "Batch inserted successfully",
                        extra={
                            "table": table,
                            "batch_size": batch_size,
                            "total_inserted": self._total_inserted,
                        }
                    )

                    # Check if we should create index
                    if self._should_check_index_creation():
                        self._check_index_creation_advice()

                    return batch_size

            except GoogleCloudError as exc:
                logger.error(
                    "BigQuery Cloud error during insert",
                    extra={
                        "table": table,
                        "error": str(exc),
                        "attempt": attempt + 1,
                    }
                )

                if attempt == self._max_retries - 1:
                    raise

                wait_time = min(2 ** attempt, 32)
                logger.info(f"Retrying after cloud error in {wait_time} seconds")
                import time
                time.sleep(wait_time)
                continue

            except Exception as exc:
                logger.error(
                    "Unexpected error during insert",
                    extra={
                        "table": table,
                        "error": str(exc),
                        "attempt": attempt + 1,
                    }
                )

                if attempt == self._max_retries - 1:
                    raise

                wait_time = min(2 ** attempt, 32)
                logger.info(f"Retrying after error in {wait_time} seconds")
                import time
                time.sleep(wait_time)
                continue

        # If we've exhausted all retries
        self._failed_batches.append({
            "table": table,
            "batch_size": batch_size,
            "retries": self._max_retries,
        })

        logger.error(
            "Failed to insert batch after all retries",
            extra={
                "table": table,
                "batch_size": batch_size,
                "failed_batches_count": len(self._failed_batches),
            }
        )

        return 0

    def _is_retryable_error(self, errors: list) -> bool:
        """
        Determine if an error is retryable.

        Common retryable errors:
        - Rate limiting (429)
        - Internal server errors (500)
        - Timeout errors
        - Connection errors
        """
        if not errors:
            return False

        for error in errors:
            if "reason" in error:
                reason = error["reason"]
                if reason in ["rateLimitExceeded", "backendError", "internalError", "timeout"]:
                    return True

            if "status" in error:
                status = error["status"]
                if status in ["RATE_LIMITED", "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED"]:
                    return True

        return False

    def _should_check_index_creation(self) -> bool:
        """Determine if we should check for index creation advice."""
        # Only check every 1000 rows inserted to reduce overhead
        return self._total_inserted % 1000 < self.batch_size

    def _check_index_creation_advice(self) -> None:
        """Log advice about index creation if table has enough data."""
        try:
            row_count = self.get_row_count_with_embeddings()
            if row_count >= self.min_rows_for_tree_ah and not self.index_exists():
                logger.info(
                    f"Table has {row_count} rows with embeddings. "
                    f"Consider creating a TREE_AH vector index for better performance "
                    f"using create_vector_index('TREE_AH')"
                )
            elif row_count >= self.min_rows_for_ivf and not self.index_exists():
                logger.info(
                    f"Table has {row_count} rows with embeddings. "
                    f"Consider creating an IVF vector index for better performance "
                    f"using create_vector_index('IVF')"
                )
        except Exception as exc:
            logger.debug("Could not check index creation advice", extra={"error": str(exc)})

    def insert_rows_batch(self, row_batches: list[list[dict[str, Any]]]) -> int:
        """
        Insert multiple batches of rows into BigQuery.

        Args:
            row_batches: List of row batches to insert

        Returns:
            Total number of rows successfully inserted
        """
        if not row_batches:
            return 0

        total_inserted = 0
        for i, batch in enumerate(row_batches):
            if not batch:
                continue

            logger.debug(
                f"Processing batch {i + 1}/{len(row_batches)}",
                extra={"batch_size": len(batch)}
            )
            total_inserted += self.insert_rows(batch)

        return total_inserted

    def embed_text(self, text: str) -> list[float]:
        """
        Generate embedding for a single text using Vertex AI.
        """
        if self.embedding_model is None:
            logger.warning("Embedding model not available")
            return []

        try:
            logger.debug("Generating embedding for text", extra={"text_length": len(text)})
            result = self.embedding_model.get_embeddings([text])[0]
            return list(result.values)
        except Exception as exc:
            logger.error("Embedding generation failed", extra={"error": str(exc)})
            return []

    def embed_text_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Generate embeddings for a batch of texts using Vertex AI.

        Args:
            texts: List of text strings to embed

        Returns:
            List of embedding vectors
        """
        if not texts:
            return []

        if self.embedding_model is None:
            logger.warning("Embedding model not available")
            return [[] for _ in texts]

        try:
            # Process in sub-batches if needed
            embeddings = []
            batch_size = self.embedding_batch_size

            for i in range(0, len(texts), batch_size):
                batch = texts[i:i + batch_size]
                try:
                    logger.debug(
                        "Generating embeddings for batch",
                        extra={
                            "batch_start": i,
                            "batch_size": len(batch),
                            "total_batches": (len(texts) + batch_size - 1) // batch_size,
                        }
                    )
                    results = self.embedding_model.get_embeddings(batch)
                    embeddings.extend([list(r.values) for r in results])
                except Exception as exc:
                    logger.error(
                        "Embedding batch generation failed",
                        extra={
                            "batch_start": i,
                            "error": str(exc),
                        }
                    )
                    # Add empty embeddings for failed batch
                    embeddings.extend([[] for _ in range(len(batch))])

            return embeddings

        except Exception as exc:
            logger.error("Embedding generation batch failed", extra={"error": str(exc)})
            return [[] for _ in texts]

    def vector_search(self, query_embedding: list[float], top_k: int) -> list[dict[str, Any]]:
        """
        Perform vector search using BigQuery's VECTOR_SEARCH function.

        Note: Works with or without index. Without index, it uses brute-force search
        which is slower but accurate.
        """
        if not self.project or not self.dataset:
            return []

        if not query_embedding:
            logger.warning("Empty query embedding provided")
            return []

        try:
            embedding_str = str(query_embedding).replace("'", "\\'")

            query = f"""
            SELECT
                base.content_text,
                base.website_url,
                base.section_name,
                base.sub_section_name,
                base.chunk_size,
                base.chunk_overlap,
                base.insert_date,
                CAST(distance AS FLOAT64) AS distance
            FROM VECTOR_SEARCH(
                TABLE `{self.table}`,
                'embedding',
                (SELECT ARRAY<FLOAT64>{embedding_str} AS embedding),
                top_k => {top_k}
            ) AS search_result
            INNER JOIN `{self.table}` AS base
            ON search_result.content_text = base.content_text
            """

            logger.debug(
                "Executing vector search",
                extra={
                    "top_k": top_k,
                    "table": self.table,
                    "has_index": self.vector_index_ready or self.index_exists(),
                }
            )

            results = self.client.query(query).result()
            return [dict(row) for row in results]

        except Exception as exc:
            logger.error("Vector search failed", extra={"error": str(exc)})
            return []

    def get_insertion_stats(self) -> dict[str, Any]:
        """
        Get statistics about insertions.

        Returns:
            Dictionary with insertion statistics
        """
        return {
            "total_inserted": self._total_inserted,
            "failed_batches": len(self._failed_batches),
            "retry_count": self._retry_count,
            "table_name": self.table_name,
            "total_rows_in_table": self.get_table_size(),
            "rows_with_embeddings": self.get_row_count_with_embeddings(),
            "index_exists": self.index_exists(),
        }

    def reset_stats(self) -> None:
        """Reset insertion statistics."""
        self._total_inserted = 0
        self._failed_batches = []
        self._retry_count = 0
        logger.info("BigQuery client statistics reset")