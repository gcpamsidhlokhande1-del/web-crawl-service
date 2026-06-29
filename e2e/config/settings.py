"""Application configuration helpers."""

import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

# Force reload of .env file
load_dotenv(override=True)


@lru_cache(maxsize=1)
def get_settings() -> Dict[str, Any]:
    """Get application settings from environment variables with caching."""
    # Parse crawl extensions from environment
    # Added 'cms' as default for Times of India articles
    crawl_extensions_str = os.getenv(
        "CRAWL_EXTENSIONS",
        "html,htm,xhtml,php,asp,aspx,jsp,text,txt,csv,pdf,md,json,xml,rss,atom,shtml,pl,py,rb,js,ts,jsx,tsx,vue,scss,css,less,cms"
    )
    crawl_extensions = [ext.strip().lower() for ext in crawl_extensions_str.split(",") if ext.strip()]

    # Parse default languages from environment
    default_languages_str = os.getenv("DEFAULT_LANGUAGES", "en")
    default_languages = [lang.strip().lower() for lang in default_languages_str.split(",") if lang.strip()]

    # Parse skip extensions
    skip_extensions_str = os.getenv(
        "SKIP_EXTENSIONS",
        "exe,dmg,zip,rar,7z,gz,tar,iso,bin,dat,mp3,mp4,avi,mkv,flv,wmv,mov,webm,pyc,pyo,so,dll,class,jar,war,ear,o,obj"
    )
    skip_extensions = [ext.strip().lower() for ext in skip_extensions_str.split(",") if ext.strip()]

    # Parse allowed content types
    allowed_content_types_str = os.getenv(
        "ALLOWED_CONTENT_TYPES",
        "text/html,text/plain,application/pdf,text/csv"
    )
    allowed_content_types = [ct.strip().lower() for ct in allowed_content_types_str.split(",") if ct.strip()]

    return {
        # ============================================
        # Google Cloud Platform Settings
        # ============================================
        "gcp_project": os.getenv("GCP_PROJECT", ""),
        "bq_dataset": os.getenv("BQ_DATASET", ""),
        "bq_table": os.getenv("BQ_TABLE", "web_crawl_data"),

        # ============================================
        # AI & Embedding Settings
        # ============================================
        "embedding_model": os.getenv("EMBEDDING_MODEL", "text-embedding-004"),
        "llm_model": os.getenv("LLM_MODEL", "gemini-2.5-pro"),
        "embedding_batch_size": int(os.getenv("EMBEDDING_BATCH_SIZE", "50")),

        # ============================================
        # Crawling Settings
        # ============================================
        "max_links": int(os.getenv("MAX_LINKS", "1000")),
        "max_depth": int(os.getenv("MAX_DEPTH", "5")),
        "request_timeout": int(os.getenv("REQUEST_TIMEOUT", "30")),
        "max_parallel_crawling": int(os.getenv("MAX_PARALLEL_CRAWLING_CONCURRENCY", "10")),
        "max_retries": int(os.getenv("MAX_RETRIES", "3")),
        "retry_delay": int(os.getenv("RETRY_DELAY", "1")),
        "user_agent": os.getenv("USER_AGENT", "Mozilla/5.0 (compatible; WebCrawlService/2.0)"),

        # File extension filtering for crawling
        "crawl_extensions": crawl_extensions,
        "skip_extensions": skip_extensions,

        # Language settings
        "default_languages": default_languages,

        # ============================================
        # Chunking Settings
        # ============================================
        "chunk_size": int(os.getenv("CHUNK_SIZE", "1000")),  # Characters per chunk
        "chunk_overlap": int(os.getenv("CHUNK_OVERLAP", "200")),
        "max_chunk_size_mb": int(os.getenv("MAX_CHUNK_SIZE_MB", "1")),  # 1MB default

        # ============================================
        # BigQuery Settings
        # ============================================
        "batch_size": int(os.getenv("BATCH_SIZE", "500")),
        "max_batch_size": int(os.getenv("MAX_BATCH_SIZE", "1000")),

        # ============================================
        # Performance Settings
        # ============================================
        "max_workers": int(os.getenv("MAX_WORKERS", os.cpu_count() * 2 if os.cpu_count() else 4)),
        "queue_size": int(os.getenv("QUEUE_SIZE", "100")),

        # ============================================
        # Logging Settings
        # ============================================
        "log_level": os.getenv("LOG_LEVEL", "INFO"),
        "log_format": os.getenv("LOG_FORMAT", "json"),

        # ============================================
        # API Settings
        # ============================================
        "api_title": os.getenv("API_TITLE", "Web Crawl Service"),
        "api_version": os.getenv("API_VERSION", "1.0.0"),
        "api_description": os.getenv(
            "API_DESCRIPTION",
            "Service for crawling websites, generating embeddings, and performing vector search"
        ),

        # ============================================
        # Rate Limiting Settings
        # ============================================
        "rate_limit_enabled": os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true",
        "rate_limit_requests": int(os.getenv("RATE_LIMIT_REQUESTS", "100")),
        "rate_limit_period": int(os.getenv("RATE_LIMIT_PERIOD", "60")),  # seconds

        # ============================================
        # Storage Settings
        # ============================================
        "storage_bucket": os.getenv("STORAGE_BUCKET", ""),
        "storage_prefix": os.getenv("STORAGE_PREFIX", "crawled_data/"),

        # ============================================
        # Vector Index Settings
        # ============================================
        "vector_index_type": os.getenv("VECTOR_INDEX_TYPE", "TREE_AH"),
        "vector_index_min_rows": int(os.getenv("VECTOR_INDEX_MIN_ROWS", "5000")),
        "vector_index_distance_type": os.getenv("VECTOR_INDEX_DISTANCE_TYPE", "COSINE"),

        # ============================================
        # Crawl Filters
        # ============================================
        "allowed_domains": os.getenv("ALLOWED_DOMAINS", "").split(",") if os.getenv("ALLOWED_DOMAINS") else [],
        "blocked_extensions": os.getenv("BLOCKED_EXTENSIONS", ".exe,.dmg,.zip,.rar,.7z").split(","),
        "allowed_content_types": allowed_content_types,

        # ============================================
        # Security Settings
        # ============================================
        "enable_ssl_verification": os.getenv("ENABLE_SSL_VERIFICATION", "true").lower() == "true",
        "max_file_size_mb": int(os.getenv("MAX_FILE_SIZE_MB", "100")),
    }


class Settings:
    """
    Singleton settings class for type-safe access with attribute notation.

    Usage:
        from e2e.config.settings import settings
        print(settings.max_links)
        print(settings.get("chunk_size", 1000))
    """

    _instance: Optional["Settings"] = None
    _settings: Dict[str, Any] = {}

    def __new__(cls) -> "Settings":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._settings = get_settings()
        return cls._instance

    def __getattr__(self, name: str) -> Any:
        """Allow attribute-style access to settings."""
        if name in self._settings:
            return self._settings[name]
        # Handle private attributes
        if name.startswith("_"):
            return super().__getattr__(name)
        raise AttributeError(f"Setting '{name}' not found. Available settings: {list(self._settings.keys())}")

    def __getitem__(self, key: str) -> Any:
        """Allow dictionary-style access to settings."""
        if key in self._settings:
            return self._settings[key]
        raise KeyError(f"Setting '{key}' not found")

    def __contains__(self, key: str) -> bool:
        """Check if a setting exists."""
        return key in self._settings

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting with a default value."""
        return self._settings.get(key, default)

    def keys(self) -> list[str]:
        """Get all setting keys."""
        return list(self._settings.keys())

    def values(self) -> list[Any]:
        """Get all setting values."""
        return list(self._settings.values())

    def items(self) -> list[tuple[str, Any]]:
        """Get all setting items."""
        return list(self._settings.items())

    def update(self, **kwargs) -> None:
        """Update settings dynamically (useful for testing)."""
        self._settings.update(kwargs)

    def reload(self) -> None:
        """Reload settings from environment variables."""
        self._settings = get_settings()

    def as_dict(self) -> Dict[str, Any]:
        """Return a copy of all settings as a dictionary."""
        return self._settings.copy()

    def to_json(self) -> str:
        """Return settings as JSON string."""
        import json
        return json.dumps(self._settings, default=str, indent=2)

    def __repr__(self) -> str:
        """String representation of settings."""
        return f"Settings({self._settings})"

    def __str__(self) -> str:
        """User-friendly string representation."""
        return f"Settings with {len(self._settings)} configuration items"


# Create a singleton instance for easy importing
settings = Settings()


# ============================================
# Helper Functions
# ============================================

def is_development() -> bool:
    """Check if running in development environment."""
    return os.getenv("ENV", "development").lower() in ["development", "dev", "local"]


def is_production() -> bool:
    """Check if running in production environment."""
    return os.getenv("ENV", "development").lower() in ["production", "prod"]


def is_testing() -> bool:
    """Check if running in testing environment."""
    return os.getenv("ENV", "development").lower() in ["testing", "test"]


def get_env() -> str:
    """Get current environment name."""
    return os.getenv("ENV", "development").lower()


def get_default_languages() -> List[str]:
    """Get default languages from settings."""
    return settings.default_languages