"""Helpers for content-type detection and document classification."""

import mimetypes
from typing import Optional

try:
    import magic
except ImportError:  # pragma: no cover - dependency may be absent in some environments
    magic = None


def detect_mime_type(content: bytes, url: str = "") -> str:
    if magic is not None:
        try:
            return magic.from_buffer(content, mime=True)
        except Exception:
            pass

    if url:
        guessed, _ = mimetypes.guess_type(url)
        if guessed:
            return guessed

    return "application/octet-stream"


def classify_content_type(content_type: str, url: str = "") -> str:
    normalized = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized.startswith("text/html") or url.lower().endswith((".html", ".htm", ".xhtml")):
        return "html"
    if normalized.startswith("application/pdf") or url.lower().endswith(".pdf"):
        return "pdf"
    if normalized.startswith("text/csv") or url.lower().endswith(".csv"):
        return "csv"
    if normalized.startswith("text/plain") or url.lower().endswith((".txt", ".md")):
        return "text"
    if normalized.startswith("image/") or url.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")):
        return "image"
    return "unknown"
