"""URL utilities for parsing and filtering crawlable URLs."""

import os
from typing import Optional, Tuple
from urllib.parse import urlparse

from e2e.config.settings import settings
from e2e.util.logging_utils import get_logger

logger = get_logger("web_crawl_service.url_utils")


def get_file_extension(url: str) -> str:
    """
    Extract file extension from URL.

    Args:
        url: The URL to extract extension from

    Returns:
        The file extension (lowercase) without the dot, or empty string if none
    """
    parsed = urlparse(url)
    path = parsed.path

    # Handle URLs with query parameters
    if '?' in path:
        path = path.split('?')[0]

    # Get extension
    _, ext = os.path.splitext(path)

    # Remove the dot and convert to lowercase
    return ext.lower()[1:] if ext else ""


def is_crawlable_extension(url: str) -> bool:
    """
    Check if a URL has a crawlable extension based on CRAWL_EXTENSIONS setting.

    Args:
        url: The URL to check

    Returns:
        True if the URL should be crawled, False otherwise
    """
    ext = get_file_extension(url)

    # If no extension, it's likely a directory or dynamic page - crawl it
    if not ext:
        return True

    # Get crawlable extensions from settings
    crawl_extensions = settings.crawl_extensions

    # Debug logging to see what extensions are available
    if ext not in crawl_extensions:
        logger.debug(f"Extension '{ext}' not found in crawl_extensions: {crawl_extensions[:20]}...")

    # Check if extension is in crawlable list
    return ext in crawl_extensions


def is_skip_extension(url: str) -> bool:
    """
    Check if a URL should be skipped based on SKIP_EXTENSIONS setting.

    Args:
        url: The URL to check

    Returns:
        True if the URL should be skipped, False otherwise
    """
    ext = get_file_extension(url)

    if not ext:
        return False

    # Get skip extensions from settings
    skip_extensions = settings.skip_extensions

    return ext in skip_extensions


def is_blocked_extension(url: str) -> bool:
    """
    Check if a URL has a blocked extension based on BLOCKED_EXTENSIONS setting.

    Note: BLOCKED_EXTENSIONS is deprecated in favor of SKIP_EXTENSIONS.
    This function is kept for backward compatibility.

    Args:
        url: The URL to check

    Returns:
        True if the URL has a blocked extension, False otherwise
    """
    ext = get_file_extension(url)

    if not ext:
        return False

    # Get blocked extensions from settings (with dot prefix)
    blocked_extensions = settings.blocked_extensions

    # Check if extension (with dot) is in blocked list
    return f".{ext}" in blocked_extensions


def is_allowed_content_type(content_type: str) -> bool:
    """
    Check if a content type is allowed based on ALLOWED_CONTENT_TYPES setting.

    Args:
        content_type: The content type to check (e.g., 'text/html' or 'text/html; charset=utf-8')

    Returns:
        True if the content type is allowed, False otherwise
    """
    if not content_type:
        return True

    # Get allowed content types from settings
    allowed_content_types = settings.allowed_content_types

    # Parse the content type to get the base type (remove charset, boundary, etc.)
    # Example: "text/html; charset=utf-8" -> "text/html"
    base_content_type = content_type.split(';')[0].strip().lower()

    # Check if content type matches any allowed pattern
    for allowed in allowed_content_types:
        allowed = allowed.strip().lower()

        # Exact match
        if base_content_type == allowed:
            return True

        # Wildcard match (e.g., 'text/*' matches 'text/html')
        if allowed.endswith('/*'):
            prefix = allowed[:-2]
            if base_content_type.startswith(prefix):
                return True

    return False


def should_crawl_url(url: str, content_type: Optional[str] = None) -> Tuple[bool, Optional[str]]:
    """
    Determine if a URL should be crawled based on all configured filters.

    This checks:
    1. SKIP_EXTENSIONS (skip list - takes precedence)
    2. CRAWL_EXTENSIONS (crawlable extensions)
    3. BLOCKED_EXTENSIONS (deprecated, but checked for backward compatibility)
    4. ALLOWED_CONTENT_TYPES (if content_type is provided)

    Args:
        url: The URL to check
        content_type: Optional content type from HTTP response

    Returns:
        Tuple of (should_crawl, reason)
    """
    ext = get_file_extension(url)

    # Priority 1: Check skip extensions (explicit skip list)
    if ext and is_skip_extension(url):
        return False, f"skipped (extension '{ext}' in SKIP_EXTENSIONS list)"

    # Priority 2: Check blocked extensions (deprecated but supported)
    if ext and is_blocked_extension(url):
        return False, f"skipped (extension '{ext}' in BLOCKED_EXTENSIONS list)"

    # Priority 3: Check content type if provided
    if content_type and not is_allowed_content_type(content_type):
        return False, f"skipped (content type '{content_type}' not in ALLOWED_CONTENT_TYPES)"

    # Priority 4: Check if extension is crawlable
    if ext and not is_crawlable_extension(url):
        return False, f"skipped (extension '{ext}' not in CRAWL_EXTENSIONS list)"

    # Priority 5: No extension - crawl it (likely HTML)
    if not ext:
        return True, "crawlable (no file extension - likely directory or dynamic page)"

    # Extension is in crawlable list
    return True, f"crawlable (extension '{ext}' in CRAWL_EXTENSIONS list)"


def get_crawl_decision_reason(url: str, content_type: Optional[str] = None) -> str:
    """
    Get a human-readable reason for why a URL should or should not be crawled.

    Args:
        url: The URL to check
        content_type: Optional content type from HTTP response

    Returns:
        A human-readable reason string
    """
    should_crawl, reason = should_crawl_url(url, content_type)
    return reason or "unknown reason"