"""Shared logging configuration for the crawl/query service."""

import json
import logging
import os
import sys
import uuid
from contextvars import ContextVar
from typing import Any, Optional

request_id_context: ContextVar[str] = ContextVar("request_id", default="")


class RequestIdFilter(logging.Filter):
    """Inject the current request ID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_context.get() or "-"
        return True


class ExtraFieldsFilter(logging.Filter):
    """Inject extra fields from the log record into the record attributes."""

    def filter(self, record: logging.LogRecord) -> bool:
        # If there are extra fields, add them as attributes to the record
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            for key, value in record.extra.items():
                setattr(record, key, value)
        return True


class JsonFormatter(logging.Formatter):
    """JSON formatter for structured logging with extra fields."""

    def __init__(self, fmt: str = None, datefmt: str = None, style: str = "%"):
        super().__init__(fmt, datefmt, style)

    def format(self, record: logging.LogRecord) -> str:
        """Format the log record as JSON."""
        # Start with base fields
        log_data = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "name": record.name,
            "message": record.getMessage(),
            "request_id": request_id_context.get() or "-",
        }

        # Add extra fields if present
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            for key, value in record.extra.items():
                # Skip None values to keep logs clean
                if value is not None:
                    log_data[key] = value

        # Add exception info if present
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        # Add stack info if present
        if record.stack_info:
            log_data["stack_info"] = record.stack_info

        # Add any other custom attributes that might have been set
        # (like from ExtraFieldsFilter)
        for key, value in record.__dict__.items():
            if key not in ["args", "asctime", "created", "exc_info", "exc_text",
                          "filename", "funcName", "levelname", "levelno", "lineno",
                          "module", "msecs", "message", "msg", "name", "pathname",
                          "process", "processName", "relativeCreated", "stack_info",
                          "thread", "threadName", "request_id", "extra"]:
                if value is not None:
                    log_data[key] = value

        return json.dumps(log_data)


class TextFormatter(logging.Formatter):
    """Text formatter that includes extra fields in the log message."""

    def __init__(self, fmt: str = None, datefmt: str = None, style: str = "%"):
        super().__init__(fmt, datefmt, style)
        self._base_format = fmt or "%(asctime)s %(levelname)s %(name)s request_id=%(request_id)s %(message)s"

    def format(self, record: logging.LogRecord) -> str:
        """Format the log record as text with extra fields appended."""
        # Get the base formatted message
        base_formatter = logging.Formatter(self._base_format, self.datefmt)
        formatted_message = base_formatter.format(record)

        # Add extra fields if present
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            extra_parts = []
            for key, value in record.extra.items():
                if value is not None:
                    extra_parts.append(f"{key}={value}")
            if extra_parts:
                formatted_message += " " + " ".join(extra_parts)

        return formatted_message


def ensure_request_id() -> str:
    """Ensure a request ID exists in the current context and return it."""
    request_id = request_id_context.get()
    if request_id:
        return request_id
    request_id = str(uuid.uuid4())
    request_id_context.set(request_id)
    return request_id


def set_request_id(request_id: str) -> None:
    """Set the request ID for the current execution context."""
    request_id_context.set(request_id)


def _resolve_log_level(level: Optional[int | str] = None) -> int:
    """Resolve a logging level from either an int or string value."""
    if isinstance(level, int):
        return level
    if isinstance(level, str) and level.strip():
        normalized = level.strip().upper()
        if normalized in logging._nameToLevel:
            return logging._nameToLevel[normalized]
        try:
            return int(normalized)
        except ValueError:
            pass
    return logging.INFO


def get_logger(name: str, level: Optional[int | str] = None) -> logging.Logger:
    """
    Create or return a logger configured for structured application logging.

    Supports two formats:
    - JSON: For structured logging (default)
    - Text: For human-readable logs with extra fields

    Set LOG_FORMAT environment variable to "json" or "text" to control the format.
    """
    logger = logging.getLogger(name)

    # Only configure if no handlers exist
    if not logger.handlers:
        # Determine log format
        log_format = os.getenv("LOG_FORMAT", "json").lower()

        # Create console handler
        handler = logging.StreamHandler(sys.stdout)

        # Add filters
        handler.addFilter(RequestIdFilter())
        handler.addFilter(ExtraFieldsFilter())

        # Set formatter based on format
        if log_format == "json":
            handler.setFormatter(JsonFormatter())
        else:
            # Text format with extra fields
            handler.setFormatter(TextFormatter(
                "%(asctime)s %(levelname)s %(name)s request_id=%(request_id)s %(message)s"
            ))

        logger.addHandler(handler)

    # Set log level
    log_level = _resolve_log_level(level or os.getenv("LOG_LEVEL", "INFO"))
    logger.setLevel(log_level)
    logger.propagate = False

    return logger


def get_json_logger(name: str, level: Optional[int | str] = None) -> logging.Logger:
    """
    Get a logger that always uses JSON format regardless of environment settings.
    """
    logger = logging.getLogger(f"json.{name}")

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.addFilter(RequestIdFilter())
        handler.addFilter(ExtraFieldsFilter())
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)

    log_level = _resolve_log_level(level or os.getenv("LOG_LEVEL", "INFO"))
    logger.setLevel(log_level)
    logger.propagate = False

    return logger


class LoggingContext:
    """
    Context manager for adding extra fields to all log messages within a scope.

    Usage:
        with LoggingContext(logger, user_id="123", action="crawl"):
            logger.info("Processing request")  # Will include user_id and action
    """

    def __init__(self, logger: logging.Logger, **kwargs):
        self.logger = logger
        self.extra = kwargs
        self._old_extra = None

    def __enter__(self):
        """Enter the context and store old extra fields."""
        self._old_extra = getattr(self.logger, '_context_extra', {})
        self.logger._context_extra = {**self._old_extra, **self.extra}
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit the context and restore old extra fields."""
        self.logger._context_extra = self._old_extra


class LoggerAdapter(logging.LoggerAdapter):
    """
    Logger adapter that adds extra fields to all log messages.

    Usage:
        logger = get_logger(__name__)
        adapter = LoggerAdapter(logger, {"service": "web_crawl"})
        adapter.info("Starting crawl")  # Will include service="web_crawl"
    """

    def process(self, msg: str, kwargs: dict) -> tuple[str, dict]:
        """Process the log message and add extra fields."""
        # Get existing extra
        extra = kwargs.get("extra", {})

        # Add adapter extra fields
        if hasattr(self, "extra"):
            extra = {**self.extra, **extra}

        # Add context extra fields
        if hasattr(self.logger, '_context_extra'):
            extra = {**self.logger._context_extra, **extra}

        if extra:
            kwargs["extra"] = extra

        return msg, kwargs


def get_adapter(name: str, **kwargs) -> LoggerAdapter:
    """
    Get a logger adapter with preset extra fields.

    Usage:
        logger = get_adapter(__name__, component="crawler", version="1.0")
        logger.info("Processing")  # Includes component and version
    """
    base_logger = get_logger(name)
    return LoggerAdapter(base_logger, kwargs)