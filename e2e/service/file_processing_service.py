"""Service for processing files from Cloud Storage."""

import asyncio
from datetime import datetime, timezone
from io import BytesIO, StringIO
from typing import Any, Optional, List
import json

from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader
from pandas import read_csv
from bs4 import BeautifulSoup

from e2e.bigquery.big_query import BigQueryClient
from e2e.config.settings import settings
from e2e.util.cloud_storage_utils import CloudStorageClient
from e2e.util.logging_utils import get_logger
from e2e.util.text_utils import clean_text, compute_checksum

logger = get_logger("web_crawl_service.file_processing")


class FileProcessingService:
    """Service for processing files from Cloud Storage."""

    def __init__(self):
        self.bq = BigQueryClient()
        self.gcs = CloudStorageClient()
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

    def extract_text_from_file(self, content: bytes, content_type: str, file_name: str) -> str:
        """
        Extract text from file based on content type.

        Args:
            content: File content as bytes
            content_type: MIME type of the content
            file_name: Name of the file

        Returns:
            Extracted text
        """
        content_type_lower = content_type.lower()
        file_name_lower = file_name.lower()

        # PDF
        if "application/pdf" in content_type_lower or file_name_lower.endswith(".pdf"):
            try:
                reader = PdfReader(BytesIO(content))
                text_blocks = [page.extract_text() or "" for page in reader.pages]
                return "\n".join(block for block in text_blocks if block)
            except Exception as exc:
                logger.error(f"Failed to parse PDF: {exc}")
                return ""

        # CSV
        if "text/csv" in content_type_lower or file_name_lower.endswith(".csv"):
            try:
                df = read_csv(StringIO(content.decode("utf-8", errors="ignore")))
                return df.to_string(index=False)
            except Exception as exc:
                logger.error(f"Failed to parse CSV: {exc}")
                return ""

        # JSON
        if "application/json" in content_type_lower or file_name_lower.endswith(".json"):
            try:
                data = json.loads(content.decode("utf-8", errors="ignore"))
                return json.dumps(data, indent=2)
            except Exception as exc:
                logger.error(f"Failed to parse JSON: {exc}")
                return ""

        # HTML
        if "text/html" in content_type_lower or file_name_lower.endswith((".html", ".htm")):
            try:
                soup = BeautifulSoup(content.decode("utf-8", errors="ignore"), "html.parser")
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                return soup.get_text(" ", strip=True)
            except Exception as exc:
                logger.error(f"Failed to parse HTML: {exc}")
                return ""

        # Text or unknown - try to decode as text
        try:
            return content.decode("utf-8", errors="ignore")
        except Exception as exc:
            logger.error(f"Failed to decode text: {exc}")
            return ""

    def process_file(self, gcs_uri: str, metadata: dict) -> dict:
        """
        Process a file from Cloud Storage.

        Args:
            gcs_uri: The GCS URI of the file
            metadata: File metadata

        Returns:
            Processing statistics
        """
        logger.info(
            f"Processing file from Cloud Storage",
            extra={"gcs_uri": gcs_uri, "metadata": metadata}
        )

        try:
            # Download the file
            content = self.gcs.download_content(gcs_uri)
            if not content:
                raise Exception(f"Failed to download file: {gcs_uri}")

            file_name = metadata.get("file_name", "unknown")
            content_type = metadata.get("content_type", "application/octet-stream")
            source_url = metadata.get("source_url", "")
            section_name = metadata.get("section_name", "")
            sub_section_name = metadata.get("sub_section_name", "")
            user = metadata.get("user", "system")

            logger.info(
                f"Processing file",
                extra={
                    "file_name": file_name,
                    "size_mb": len(content) / (1024 * 1024),
                    "content_type": content_type,
                }
            )

            # Extract text from file
            text = self.extract_text_from_file(content, content_type, file_name)
            if not text:
                logger.warning(f"No text extracted from file: {file_name}")
                return {
                    "status": "completed",
                    "inserted_rows": 0,
                    "total_chunks": 0,
                    "file_name": file_name,
                }

            # Chunk the text
            chunks = self.text_splitter.split_text(text)
            if not chunks:
                logger.warning(f"No chunks created from file: {file_name}")
                return {
                    "status": "completed",
                    "inserted_rows": 0,
                    "total_chunks": 0,
                    "file_name": file_name,
                }

            logger.info(f"Created {len(chunks)} chunks from {file_name}")

            # Generate embeddings
            embeddings = self._generate_embeddings(chunks)

            # Save to BigQuery
            rows = self._prepare_rows(
                file_name=file_name,
                source_url=source_url,
                section_name=section_name,
                sub_section_name=sub_section_name,
                chunks=chunks,
                embeddings=embeddings,
                user=user,
            )

            inserted = self.bq.insert_rows(rows)

            logger.info(
                f"File processed successfully",
                extra={
                    "file_name": file_name,
                    "chunks_created": len(chunks),
                    "rows_inserted": inserted,
                }
            )

            return {
                "status": "completed",
                "inserted_rows": inserted,
                "total_chunks": len(chunks),
                "file_name": file_name,
            }

        except Exception as exc:
            logger.error(f"Failed to process file: {exc}")
            return {
                "status": "failed",
                "error": str(exc),
                "file_name": metadata.get("file_name", "unknown"),
            }

    def _generate_embeddings(self, chunks: List[str]) -> List[List[float]]:
        """Generate embeddings for chunks."""
        embeddings = []
        bq_client = BigQueryClient()

        for chunk in chunks:
            try:
                embedding = bq_client.embed_text(chunk)
                embeddings.append(embedding if embedding else [])
            except Exception as exc:
                logger.warning(f"Embedding generation failed for chunk", extra={"error": str(exc)})
                embeddings.append([])
        return embeddings

    def _prepare_rows(
            self,
            file_name: str,
            source_url: str,
            section_name: str,
            sub_section_name: str,
            chunks: List[str],
            embeddings: List[List[float]],
            user: str,
    ) -> List[dict]:
        """Prepare rows for BigQuery insertion."""
        rows = []
        for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            if not chunk.strip():
                continue

            rows.append({
                "file_name": file_name,
                "content_text": chunk,
                "section_name": section_name or "",
                "sub_section_name": sub_section_name or "",
                "website_url": source_url,
                "check_sum": compute_checksum(f"{source_url}:{chunk}"),
                "chunk_size": settings.chunk_size,
                "chunk_overlap": settings.chunk_overlap,
                "insert_user": user,
                "insert_date": datetime.now(timezone.utc).isoformat(),
                "embedding": embedding if embedding else [],
            })

        return rows