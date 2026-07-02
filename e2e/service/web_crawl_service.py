"""Service for crawling pages, splitting content, and storing embeddings with async/concurrent processing."""

import asyncio
from collections import deque
from datetime import datetime, timezone
from io import BytesIO, StringIO
from typing import Any, Optional, List
from urllib.parse import urljoin, urlparse

import aiohttp
from bs4 import BeautifulSoup
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pandas import read_csv
from pypdf import PdfReader

from e2e.bigquery.big_query import BigQueryClient
from e2e.config.settings import settings
from e2e.model.request_response import CrawlRequest
from e2e.util.context_executor import ContextThreadPoolExecutor
from e2e.util.file_utils import classify_content_type, detect_mime_type
from e2e.util.logging_utils import get_logger
from e2e.util.text_utils import clean_text, compute_checksum, extract_headings, normalize_url
from e2e.util.url_utils import (
    get_file_extension,
    is_allowed_content_type,
    should_crawl_url,
)

logger = get_logger("web_crawl_service.crawler")


class WebCrawlService:
    """Concurrent web crawler with async I/O and parallel processing."""

    def __init__(self) -> None:
        self.bq = BigQueryClient()
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )
        self._session: Optional[aiohttp.ClientSession] = None

        # Use context-aware executors for all thread pools
        self._executor = ContextThreadPoolExecutor(
            max_workers=settings.max_workers,
            thread_name_prefix="crawl_worker"
        )

        self._semaphore = asyncio.Semaphore(settings.max_parallel_crawling)
        self._visited_urls: set[str] = set()
        self._url_queue: deque = deque()  # Stores (url, depth) tuples
        self._processed_count = 0
        self._chunk_buffer: list[dict] = []
        self._batch_size = settings.batch_size
        self._embedding_batch_size = settings.embedding_batch_size

        self._chunking_executor = ContextThreadPoolExecutor(
            max_workers=settings.max_workers // 2,
            thread_name_prefix="chunk_worker"
        )

        self._embedding_executor = ContextThreadPoolExecutor(
            max_workers=min(settings.max_workers // 2, 4),
            thread_name_prefix="embed_worker"
        )

        self._failed_urls: list[str] = []
        self._skipped_urls: list[dict[str, str]] = []  # Track skipped URLs with reasons
        self._stats: dict[str, Any] = {}

        # Log settings at startup
        # Log settings at startup with detailed extension list
        logger.info(
            "WebCrawlService initialized with settings",
            extra={
                "max_links": settings.max_links,
                "max_workers": settings.max_workers,
                "max_parallel": settings.max_parallel_crawling,
                "chunk_size": settings.chunk_size,
                "batch_size": settings.batch_size,
                "crawl_extensions": settings.crawl_extensions,
                "crawl_extensions_count": len(settings.crawl_extensions),
                "skip_extensions": settings.skip_extensions,
                "allowed_content_types": settings.allowed_content_types,
                "default_languages": settings.default_languages,
            }
        )

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit with cleanup."""
        await self.cleanup()

    async def cleanup(self) -> None:
        """Clean up resources."""
        if self._session and not self._session.closed:
            await self._session.close()
        self._executor.shutdown(wait=False)
        self._chunking_executor.shutdown(wait=False)
        self._embedding_executor.shutdown(wait=False)

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Ensure an async HTTP session exists with proper headers and configuration."""
        if self._session is None or self._session.closed:
            # Create a cookie jar for session persistence
            cookie_jar = aiohttp.CookieJar(unsafe=True)

            # Configure timeout
            timeout = aiohttp.ClientTimeout(
                total=settings.request_timeout,
                connect=settings.request_timeout,
                sock_read=settings.request_timeout
            )

            # Headers that mimic a real browser
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Cache-Control": "max-age=0",
                "Referer": "https://www.google.com/",
                "DNT": "1",
            }

            # Create session with proper configuration
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                headers=headers,
                cookie_jar=cookie_jar,
                connector=aiohttp.TCPConnector(
                    limit=settings.max_parallel_crawling * 2,
                    limit_per_host=settings.max_parallel_crawling,
                    ttl_dns_cache=300,
                    enable_cleanup_closed=True,
                    force_close=False,
                ),
            )

            logger.debug("Created new HTTP session with browser headers")

        return self._session

    def _detect_language(self, text: str) -> str:
        """
        Detect the language of the text using simple heuristics.

        For production, consider using a proper language detection library like:
        - langdetect
        - fasttext
        - Google Cloud Translation API

        Args:
            text: The text to detect language for

        Returns:
            ISO 639-1 language code (e.g., 'en', 'hi', 'es')
        """
        if not text:
            return "unknown"

        # Simple heuristic: check for English characters
        # Count English letters vs non-English
        english_count = 0
        non_english_count = 0

        for char in text[:1000]:  # Sample first 1000 characters
            if char.isalpha():
                if 'a' <= char.lower() <= 'z':
                    english_count += 1
                else:
                    non_english_count += 1

        # If more than 70% English letters, consider it English
        total = english_count + non_english_count
        if total > 0 and english_count / total > 0.7:
            return "en"

        # Check for Hindi script (Devanagari)
        # Devanagari Unicode range: U+0900–U+097F
        devanagari_count = 0
        for char in text[:1000]:
            if '\u0900' <= char <= '\u097F':
                devanagari_count += 1

        if devanagari_count > 10:  # At least 10 Devanagari characters
            return "hi"

        # Check for Spanish
        spanish_count = 0
        spanish_chars = set("áéíóúñü¿¡")
        for char in text[:1000]:
            if char.lower() in spanish_chars:
                spanish_count += 1

        if spanish_count > 3:
            return "es"

        # Default to English if text is mostly ASCII
        ascii_count = sum(1 for char in text[:1000] if ord(char) < 128)
        if ascii_count / max(len(text[:1000]), 1) > 0.8:
            return "en"

        return "unknown"

    def _is_allowed_domain(self, url: str, allowed_domains: List[str]) -> bool:
        """
        Check if a URL belongs to an allowed domain.

        Args:
            url: The URL to check
            allowed_domains: List of allowed domains

        Returns:
            True if the URL domain is allowed, False otherwise
        """
        if not allowed_domains:
            return True

        parsed_url = urlparse(url)
        domain = parsed_url.netloc.lower()

        # Remove www prefix for comparison
        if domain.startswith("www."):
            domain = domain[4:]

        for allowed in allowed_domains:
            allowed_lower = allowed.lower()
            if allowed_lower.startswith("www."):
                allowed_lower = allowed_lower[4:]

            # Check exact match or subdomain match
            if domain == allowed_lower or domain.endswith(f".{allowed_lower}"):
                return True

        return False

    def _is_allowed_path(self, url: str, allowed_paths: Optional[List[str]]) -> bool:
        """
        Check if a URL path is allowed based on allowed_paths list.

        If allowed_paths is None or empty, all paths are allowed.

        Args:
            url: The URL to check
            allowed_paths: List of allowed path prefixes (None means all paths allowed)

        Returns:
            True if the URL path is allowed, False otherwise
        """
        # If no allowed_paths specified, allow all paths
        if not allowed_paths:
            return True

        parsed_url = urlparse(url)
        path = parsed_url.path

        # Normalize path: ensure it starts with /
        if not path.startswith("/"):
            path = "/" + path

        # Remove trailing slash for comparison (except root)
        if path != "/":
            path = path.rstrip("/")

        # Check if path starts with any allowed path
        for allowed_path in allowed_paths:
            # Normalize allowed path
            if not allowed_path.startswith("/"):
                allowed_path = "/" + allowed_path
            if allowed_path != "/":
                allowed_path = allowed_path.rstrip("/")

            # Check if path starts with allowed_path
            # Also allow exact match
            if path == allowed_path or path.startswith(allowed_path + "/"):
                return True

        return False

    async def crawl_website(self, payload: CrawlRequest) -> dict[str, Any]:
        """
        Crawl a website asynchronously with parallel processing.

        Returns:
            Dictionary with crawl statistics
        """
        root_url = str(payload.website_url)
        max_depth = payload.depth

        # Extract domain from root URL
        root_domain = urlparse(root_url).netloc

        # Build allowed domains list
        # Default: use the root domain if not specified
        if payload.allowed_domains is not None:
            allowed_domains = payload.allowed_domains
        else:
            allowed_domains = [root_domain]

        # Remove any protocol prefixes and clean up
        allowed_domains = [domain.replace("http://", "").replace("https://", "").strip("/") for domain in allowed_domains]

        # Build allowed paths list
        # Default: None means all paths are allowed
        allowed_paths = payload.allowed_paths  # Can be None, empty list, or list of paths

        # Language settings - use request languages or fall back to default from .env
        if payload.allowed_languages is not None:
            allowed_languages = payload.allowed_languages
        else:
            allowed_languages = settings.default_languages

        # Ensure we have at least one language
        if not allowed_languages:
            allowed_languages = ["en", "us"]

        # Max links override
        max_links = payload.max_links or settings.max_links

        logger.info(
            "Starting concurrent crawl",
            extra={
                "root_url": root_url,
                "root_domain": root_domain,
                "user": payload.user,
                "max_links": max_links,
                "max_depth": max_depth,
                "max_parallel": settings.max_parallel_crawling,
                "max_workers": settings.max_workers,
                "allowed_domains": allowed_domains,
                "allowed_paths": allowed_paths if allowed_paths is not None else "ALL",
                "allowed_languages": allowed_languages,
                "crawl_extensions": settings.crawl_extensions,
                "skip_extensions": settings.skip_extensions,
                "allowed_content_types": settings.allowed_content_types,
            }
        )

        # Initialize state
        self._visited_urls = set()
        self._url_queue = deque([(root_url, 0)])  # (url, depth)
        self._processed_count = 0
        self._chunk_buffer = []
        self._failed_urls = []
        self._skipped_urls = []
        self._stats = {
            "total_links_discovered": 0,
            "total_pages_processed": 0,
            "total_chunks_created": 0,
            "total_rows_inserted": 0,
            "failed_urls": [],
            "skipped_urls": [],
            "start_time": datetime.now(timezone.utc).isoformat()
        }

        try:
            await self._ensure_session()

            # Continue processing until queue is empty or max_links reached
            while self._url_queue and len(self._visited_urls) < max_links:
                tasks = []
                batch_size = min(
                    settings.max_parallel_crawling * 2,
                    len(self._url_queue)
                )

                # Process a batch of URLs
                for _ in range(batch_size):
                    if not self._url_queue:
                        break

                    url, current_depth = self._url_queue.popleft()

                    # Skip if already visited or depth exceeds max
                    if url in self._visited_urls or current_depth > max_depth:
                        continue

                    # Check if URL has crawlable extension
                    should_crawl, reason = should_crawl_url(url)

                    if not should_crawl:
                        self._skipped_urls.append({"url": url, "reason": reason})
                        logger.info(
                            f"Skipping URL: {reason}",
                            extra={
                                "url": url,
                                "extension": get_file_extension(url),
                                "reason": reason
                            }
                        )
                        continue

                    self._visited_urls.add(url)
                    self._stats["total_links_discovered"] += 1

                    # Create task with semaphore control
                    task = asyncio.create_task(
                        self._crawl_with_semaphore(
                            url, payload.user, root_url, current_depth,
                            allowed_domains, allowed_paths, allowed_languages
                        )
                    )
                    tasks.append(task)

                # Process this batch
                if tasks:
                    logger.info(
                        f"Processing batch of {len(tasks)} URLs",
                        extra={
                            "batch_size": len(tasks),
                            "queue_remaining": len(self._url_queue),
                            "visited_count": len(self._visited_urls),
                            "skipped_count": len(self._skipped_urls),
                        }
                    )
                    await self._process_task_batch(tasks)

            # Flush remaining chunks
            if self._chunk_buffer:
                await self._flush_chunk_buffer()

        except Exception as exc:
            logger.error("Crawl failed", extra={"error": str(exc)})
            raise
        finally:
            # Update stats
            self._stats["total_pages_processed"] = self._processed_count
            self._stats["failed_urls"] = self._failed_urls
            self._stats["skipped_urls"] = self._skipped_urls
            self._stats["end_time"] = datetime.now(timezone.utc).isoformat()

        logger.info(
            "Crawl completed",
            extra={
                "root_url": root_url,
                "stats": self._stats
            }
        )

        return self._stats

    async def _process_task_batch(self, tasks: list[asyncio.Task]) -> None:
        """Process a batch of crawl tasks."""
        if not tasks:
            return

        # Wait for all tasks to complete
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Process results
        for result in results:
            if isinstance(result, Exception):
                logger.warning("Task failed", extra={"error": str(result)})
            elif result:
                pass

    async def _crawl_with_semaphore(
        self,
        url: str,
        user: str,
        root_url: str,
        depth: int,
        allowed_domains: List[str],
        allowed_paths: Optional[List[str]],
        allowed_languages: List[str]
    ) -> Optional[dict[str, Any]]:
        """
        Crawl a URL with semaphore-based concurrency control.
        """
        async with self._semaphore:
            return await self._crawl_url(url, user, root_url, depth, allowed_domains, allowed_paths, allowed_languages)

    async def _crawl_url(
        self,
        url: str,
        user: str,
        root_url: str,
        depth: int,
        allowed_domains: List[str],
        allowed_paths: Optional[List[str]],
        allowed_languages: List[str]
    ) -> Optional[dict[str, Any]]:
        """
        Crawl a single URL asynchronously.
        """
        logger.debug("Processing URL", extra={"url": url, "depth": depth})

        try:
            # Fetch and extract content
            content_text, metadata = await self._fetch_and_extract_async(url)

            if content_text:
                # Detect language of the content
                detected_language = self._detect_language(content_text)

                # Check if detected language is allowed
                if detected_language != "unknown" and detected_language not in allowed_languages:
                    logger.info(
                        f"Skipping URL due to language: {detected_language} (allowed: {allowed_languages})",
                        extra={
                            "url": url,
                            "detected_language": detected_language,
                            "allowed_languages": allowed_languages
                        }
                    )
                    self._skipped_urls.append({
                        "url": url,
                        "reason": f"Language '{detected_language}' not in allowed list"
                    })
                    return {"url": url, "processed": False, "depth": depth, "skipped": True}

                self._processed_count += 1
                logger.info(
                    "Extracted content",
                    extra={
                        "url": url,
                        "content_length": len(content_text),
                        "processed": self._processed_count,
                        "depth": depth,
                        "detected_language": detected_language
                    }
                )

                # Process content and create chunks
                await self._process_content_async(
                    source_url=url,
                    content_text=content_text,
                    section_name=metadata.get("section_name", ""),
                    sub_section_name=metadata.get("sub_section_name", ""),
                    user=user,
                )

            # Log link discovery
            total_links = len(metadata.get("links", []))
            logger.info(
                f"Found {total_links} links on page",
                extra={
                    "url": url,
                    "total_links": total_links,
                    "depth": depth
                }
            )

            # Add new links to queue with incremented depth (filtering by extension, domain, and path)
            next_depth = depth + 1
            links_added = 0
            links_skipped = 0

            for link in metadata.get("links", []):
                normalized_link = normalize_url(link)
                if not normalized_link:
                    continue

                # Check if link should be crawled based on extension
                should_crawl, reason = should_crawl_url(normalized_link)

                if not should_crawl:
                    links_skipped += 1
                    logger.debug(
                        f"Skipping link: {reason}",
                        extra={
                            "link": normalized_link,
                            "extension": get_file_extension(normalized_link),
                            "reason": reason
                        }
                    )
                    continue

                # Check if link is in allowed domains
                if not self._is_allowed_domain(normalized_link, allowed_domains):
                    links_skipped += 1
                    logger.debug(
                        f"Skipping link: domain not in allowed list",
                        extra={
                            "link": normalized_link,
                            "allowed_domains": allowed_domains
                        }
                    )
                    continue

                # Check if link path is allowed (if allowed_paths is specified)
                if allowed_paths is not None and not self._is_allowed_path(normalized_link, allowed_paths):
                    links_skipped += 1
                    logger.debug(
                        f"Skipping link: path not in allowed paths",
                        extra={
                            "link": normalized_link,
                            "allowed_paths": allowed_paths
                        }
                    )
                    continue

                if (
                    normalized_link not in self._visited_urls
                    and not self._is_link_in_queue(normalized_link)
                    and self._should_follow(normalized_link, root_url)
                ):
                    self._url_queue.append((normalized_link, next_depth))
                    self._stats["total_links_discovered"] += 1
                    links_added += 1

            if links_added > 0 or links_skipped > 0:
                logger.info(
                    f"Added {links_added} new links to queue, skipped {links_skipped}",
                    extra={
                        "url": url,
                        "links_added": links_added,
                        "links_skipped": links_skipped,
                        "queue_size": len(self._url_queue),
                        "visited_count": len(self._visited_urls)
                    }
                )

            return {"url": url, "processed": True, "depth": depth}

        except Exception as exc:
            logger.exception(
                "Failed to crawl URL",
                extra={"url": url, "error": str(exc), "error_type": type(exc).__name__}
            )
            self._failed_urls.append(url)
            return None

    def _is_link_in_queue(self, link: str) -> bool:
        """Check if a link is already in the queue."""
        return any(url == link for url, _ in self._url_queue)

    async def _fetch_and_extract_async(self, url: str) -> tuple[str, dict[str, Any]]:
        """
        Fetch and extract content asynchronously.
        """
        session = await self._ensure_session()

        # Retry logic
        last_exception = None
        for attempt in range(settings.max_retries):
            try:
                logger.debug(
                    f"Fetching URL (attempt {attempt + 1}/{settings.max_retries})",
                    extra={"url": url}
                )

                # Use aiohttp with proper settings
                async with session.get(
                        url,
                        allow_redirects=True,
                        max_redirects=10,
                        ssl=settings.enable_ssl_verification,
                ) as response:
                    # Get content type from response
                    content_type = response.headers.get("content-type", "")

                    # Check if content type is allowed
                    if not is_allowed_content_type(content_type):
                        logger.info(
                            f"Skipping URL due to content type: {content_type}",
                            extra={
                                "url": url,
                                "content_type": content_type,
                                "allowed_content_types": settings.allowed_content_types
                            }
                        )
                        return "", {"links": [], "section_name": "", "sub_section_name": ""}

                    # Log response status
                    logger.info(
                        f"Response received",
                        extra={
                            "url": url,
                            "status_code": response.status,
                            "content_type": content_type,
                            "content_length": response.headers.get("content-length", "unknown")
                        }
                    )

                    # Raise for status
                    response.raise_for_status()

                    # Read content
                    content_bytes = await response.read()

                    # Check file size limit
                    if len(content_bytes) > settings.max_file_size_mb * 1024 * 1024:
                        logger.warning(
                            f"File too large, skipping",
                            extra={
                                "url": url,
                                "size_mb": len(content_bytes) / (1024 * 1024),
                                "max_size_mb": settings.max_file_size_mb
                            }
                        )
                        return "", {"links": [], "section_name": "", "sub_section_name": ""}

                    # Check if we got meaningful content
                    if len(content_bytes) < 1000:
                        preview = content_bytes[:500].decode("utf-8", errors="ignore")
                        logger.warning(
                            "Very small content received",
                            extra={
                                "url": url,
                                "content_length": len(content_bytes),
                                "preview": preview[:200]
                            }
                        )

                    # Process in thread pool for CPU-bound operations
                    loop = asyncio.get_event_loop()
                    result = await loop.run_in_executor(
                        self._executor,
                        self._process_fetched_content,
                        content_bytes,
                        content_type,
                        url
                    )
                    return result

            except aiohttp.ClientResponseError as exc:
                logger.error(
                    f"HTTP error fetching URL",
                    extra={
                        "url": url,
                        "status": exc.status,
                        "message": exc.message,
                        "attempt": attempt + 1,
                    }
                )
                last_exception = exc
                if attempt == settings.max_retries - 1:
                    raise
                wait_time = settings.retry_delay * (attempt + 1)
                await asyncio.sleep(wait_time)
                continue

            except aiohttp.ClientConnectionError as exc:
                logger.warning(
                    f"Connection error fetching URL",
                    extra={"url": url, "error": str(exc), "attempt": attempt + 1}
                )
                last_exception = exc
                if attempt == settings.max_retries - 1:
                    raise
                wait_time = settings.retry_delay * (attempt + 1)
                await asyncio.sleep(wait_time)
                continue

            except asyncio.TimeoutError as exc:
                logger.warning(
                    f"Timeout fetching URL",
                    extra={"url": url, "attempt": attempt + 1}
                )
                last_exception = exc
                if attempt == settings.max_retries - 1:
                    raise
                wait_time = settings.retry_delay * (attempt + 1)
                await asyncio.sleep(wait_time)
                continue

            except Exception as exc:
                logger.error(
                    f"Unexpected error fetching URL",
                    extra={"url": url, "error": str(exc), "error_type": type(exc).__name__, "attempt": attempt + 1}
                )
                last_exception = exc
                if attempt == settings.max_retries - 1:
                    raise
                wait_time = settings.retry_delay * (attempt + 1)
                await asyncio.sleep(wait_time)
                continue

        # If we get here, all retries failed
        if last_exception:
            raise last_exception
        raise Exception(f"Failed to fetch URL after {settings.max_retries} attempts: {url}")

    def _process_fetched_content(
            self,
            content_bytes: bytes,
            content_type: str,
            url: str
    ) -> tuple[str, dict[str, Any]]:
        """
        Process fetched content (CPU-bound).
        """
        mime_type = detect_mime_type(content_bytes, url)
        content_kind = classify_content_type(content_type or mime_type, url)

        if content_kind == "unknown" and mime_type and mime_type != content_type:
            content_kind = classify_content_type(mime_type, url)

        if content_kind == "unknown" and (
                b"<html" in content_bytes.lower() or b"<!doctype html" in content_bytes.lower()
        ):
            content_kind = "html"

        # Process based on content type
        if content_kind == "html":
            return self._parse_html(content_bytes.decode("utf-8", errors="ignore"), url)
        elif content_kind == "pdf":
            return self._parse_pdf(content_bytes, url)
        elif content_kind == "csv":
            return self._parse_csv(content_bytes.decode("utf-8", errors="ignore"), url)
        elif content_kind in {"text", "image"}:
            text = content_bytes.decode("utf-8", errors="ignore") if content_kind == "text" else ""
            return text, {"links": [], "section_name": "", "sub_section_name": ""}

        return "", {"links": [], "section_name": "", "sub_section_name": ""}

    async def _process_content_async(
            self,
            source_url: str,
            content_text: str,
            section_name: str,
            sub_section_name: str,
            user: str
    ) -> None:
        """
        Process content: chunk, generate embeddings, and prepare for storage.
        """
        loop = asyncio.get_event_loop()

        # Step 1: Chunk the text (CPU-bound)
        chunks = await loop.run_in_executor(
            self._chunking_executor,
            self._chunk_text,
            content_text
        )

        if not chunks:
            return

        self._stats["total_chunks_created"] += len(chunks)
        logger.debug(
            f"Created {len(chunks)} chunks from {source_url}",
            extra={"source_url": source_url, "chunk_count": len(chunks)}
        )

        # Step 2: Generate embeddings (CPU/GPU-bound, batch processing)
        embeddings = await self._generate_embeddings_batch(chunks)

        # Step 3: Prepare rows for insertion
        rows = []
        for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            if not chunk.strip():
                continue

            rows.append({
                "file_name": source_url,
                "content_text": chunk,
                "section_name": section_name,
                "sub_section_name": sub_section_name,
                "website_url": source_url,
                "check_sum": compute_checksum(f"{source_url}:{chunk}"),
                "chunk_size": settings.chunk_size,
                "chunk_overlap": settings.chunk_overlap,
                "insert_user": user,
                "insert_date": datetime.now(timezone.utc).isoformat(),
                "embedding": embedding if embedding else [],
            })

            # Buffer management - flush when buffer is full
            self._chunk_buffer.append(rows[-1])
            if len(self._chunk_buffer) >= self._batch_size:
                await self._flush_chunk_buffer()

    def _chunk_text(self, text: str) -> list[str]:
        """
        Chunk text using the configured splitter (CPU-bound).
        """
        try:
            # Limit text size to prevent memory issues
            max_chunk_size = settings.max_chunk_size_mb * 1024 * 1024  # Convert MB to bytes
            if len(text.encode("utf-8")) > max_chunk_size:
                logger.warning(
                    "Text too large, truncating",
                    extra={"text_size_mb": len(text.encode("utf-8")) / (1024 * 1024)}
                )
                text = text[:max_chunk_size]

            return self.text_splitter.split_text(text)
        except Exception as exc:
            logger.error("Chunking failed", extra={"error": str(exc)})
            return []

    async def _generate_embeddings_batch(self, chunks: list[str]) -> list[list[float]]:
        """
        Generate embeddings for a batch of chunks asynchronously.
        """
        if not chunks:
            return []

        embeddings = []
        loop = asyncio.get_event_loop()

        # Process in sub-batches for embedding generation
        batch_size = self._embedding_batch_size
        for i in range(0, len(chunks), batch_size):
            batch = chunks[i:i + batch_size]

            try:
                # Generate embeddings in thread pool (CPU-bound)
                batch_embeddings = await loop.run_in_executor(
                    self._embedding_executor,
                    self._embed_text_batch,
                    batch
                )
                embeddings.extend(batch_embeddings)
            except Exception as exc:
                logger.error(
                    "Embedding batch failed",
                    extra={"batch": i // batch_size, "error": str(exc)}
                )
                # Add empty embeddings for failed chunks
                embeddings.extend([[] for _ in range(len(batch))])

        return embeddings

    def _embed_text_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Generate embeddings for a batch of texts (CPU-bound).
        """
        embeddings = []
        for text in texts:
            try:
                embedding = self.bq.embed_text(text)
                embeddings.append(embedding if embedding else [])
            except Exception as exc:
                logger.warning("Embedding generation failed for chunk", extra={"error": str(exc)})
                embeddings.append([])
        return embeddings

    async def _flush_chunk_buffer(self) -> None:
        """
        Flush the chunk buffer to BigQuery.
        """
        if not self._chunk_buffer:
            return

        try:
            # Insert chunks in batch
            inserted = self.bq.insert_rows(self._chunk_buffer)
            self._stats["total_rows_inserted"] += inserted

            logger.info(
                "Flushed chunk buffer",
                extra={
                    "batch_size": len(self._chunk_buffer),
                    "inserted": inserted,
                    "total_inserted": self._stats["total_rows_inserted"]
                }
            )

            # Clear buffer
            self._chunk_buffer = []

        except Exception as exc:
            logger.error(
                "Failed to flush chunk buffer",
                extra={"error": str(exc), "buffer_size": len(self._chunk_buffer)}
            )
            self._chunk_buffer = []
            raise

    def _parse_html(self, html_text: str, url: str) -> tuple[str, dict[str, Any]]:
        """
        Parse HTML content (CPU-bound) with improved content extraction.
        """
        soup = BeautifulSoup(html_text, "html.parser")

        # Remove unwanted tags
        for tag in soup(["script", "style", "noscript", "meta", "link"]):
            tag.decompose()

        text_blocks = []

        # Try to get content from common content areas
        content_selectors = [
            "p", "li", "h1", "h2", "h3", "h4", "h5", "h6",
            "section", "article", "td", "th",
            "div.content", "div.main", "div.post", "div.article",
            "main", "div[role='main']", "div.body-text", "div.entry-content",
            "div.post-content", "div.article-body", "div.story-content"
        ]

        # First try specific content selectors
        for selector in content_selectors:
            try:
                if selector.startswith("div.") or selector.startswith("div[") or selector.startswith("main"):
                    elements = soup.select(selector)
                else:
                    elements = soup.find_all(selector)

                for element in elements:
                    text = clean_text(element.get_text(" ", strip=True))
                    if text and len(text) > 20:  # Only add meaningful text blocks
                        text_blocks.append(text)
            except Exception:
                # Skip if selector fails
                continue

        # If no content found with specific selectors, get all text from content tags
        if not text_blocks:
            for tag_name in ["p", "div", "span", "h1", "h2", "h3", "h4", "h5", "h6", "li"]:
                for element in soup.find_all(tag_name):
                    text = clean_text(element.get_text(" ", strip=True))
                    if text and len(text) > 20:
                        text_blocks.append(text)

        # Fallback: just get all text
        if not text_blocks:
            fallback_text = clean_text(soup.get_text(" ", strip=True))
            if fallback_text:
                text_blocks = [fallback_text]

        # Join all text blocks with newlines
        content_text = "\n".join(text_blocks)

        # Extract title
        title = clean_text(soup.title.get_text(" ", strip=True)) if soup.title else ""

        # Extract headings for section information
        section_name, sub_section_name = extract_headings(html_text)
        if not section_name and title:
            section_name = title

        # Extract all links (including external ones)
        links = []
        for anchor in soup.find_all("a", href=True):
            href = anchor.get("href")
            if href and not href.startswith("#") and not href.startswith("javascript:"):
                target = urljoin(url, href)
                if target and target.startswith(("http://", "https://")):
                    links.append(target)

        # Remove duplicate links while preserving order
        seen = set()
        unique_links = []
        for link in links:
            if link not in seen:
                seen.add(link)
                unique_links.append(link)

        return content_text, {
            "links": unique_links,
            "section_name": section_name,
            "sub_section_name": sub_section_name,
        }

    def _parse_pdf(self, data: bytes, url: str) -> tuple[str, dict[str, Any]]:
        """
        Parse PDF content (CPU-bound).
        """
        reader = PdfReader(BytesIO(data))
        text_blocks = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(block for block in text_blocks if block), {
            "links": [],
            "section_name": "",
            "sub_section_name": "",
        }

    def _parse_csv(self, content: str, url: str) -> tuple[str, dict[str, Any]]:
        """
        Parse CSV content (CPU-bound).
        """
        frame = read_csv(StringIO(content))
        return frame.to_string(index=False), {
            "links": [],
            "section_name": "",
            "sub_section_name": "",
        }

    def _should_follow(self, link: str, root_url: str) -> bool:
        """
        Determine if a link should be followed.

        By default, only follows same-domain links.
        To allow external domains, modify the allowed_external_domains list.
        """
        normalized = normalize_url(link)
        if not normalized:
            return False

        parsed_link = urlparse(normalized)
        parsed_root = urlparse(root_url)

        # Skip non-http/https links
        if parsed_link.scheme not in {"http", "https"}:
            return False

        # Allow same domain links
        if parsed_link.netloc == parsed_root.netloc:
            return True

        # Optional: Allow specific external domains
        # Example: allowed_external_domains = ["iana.org", "example.com"]
        allowed_external_domains = []
        if allowed_external_domains:
            return any(parsed_link.netloc.endswith(domain) for domain in allowed_external_domains)

        # Default: only follow same domain
        return False