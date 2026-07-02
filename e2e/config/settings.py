"""Application configuration helpers."""

import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

load_dotenv(override=True)


@lru_cache(maxsize=1)
def get_settings() -> Dict[str, Any]:
    """Get application settings from environment variables with caching."""
    # Parse crawl extensions from environment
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
        "text/html,text/plain,application/pdf,text/csv,application/json"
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
        # Cloud Storage Settings
        # ============================================
        "storage_bucket": os.getenv("STORAGE_BUCKET", ""),
        "storage_prefix": os.getenv("STORAGE_PREFIX", "crawled_data/"),
        "large_file_threshold_mb": int(os.getenv("LARGE_FILE_THRESHOLD_MB", "1")),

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
        "chunk_size": int(os.getenv("CHUNK_SIZE", "1000")),
        "chunk_overlap": int(os.getenv("CHUNK_OVERLAP", "200")),
        "max_chunk_size_mb": int(os.getenv("MAX_CHUNK_SIZE_MB", "1")),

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
        "rate_limit_period": int(os.getenv("RATE_LIMIT_PERIOD", "60")),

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
    """Singleton settings class for type-safe access."""

    _instance: Optional["Settings"] = None
    _settings: Dict[str, Any] = {}

    def __new__(cls) -> "Settings":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._settings = get_settings()
        return cls._instance

    def __getattr__(self, name: str) -> Any:
        if name in self._settings:
            return self._settings[name]
        if name.startswith("_"):
            return super().__getattr__(name)
        raise AttributeError(f"Setting '{name}' not found. Available settings: {list(self._settings.keys())}")

    def __getitem__(self, key: str) -> Any:
        if key in self._settings:
            return self._settings[key]
        raise KeyError(f"Setting '{key}' not found")

    def __contains__(self, key: str) -> bool:
        return key in self._settings

    def get(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def keys(self) -> list[str]:
        return list(self._settings.keys())

    def values(self) -> list[Any]:
        return list(self._settings.values())

    def items(self) -> list[tuple[str, Any]]:
        return list(self._settings.items())

    def update(self, **kwargs) -> None:
        self._settings.update(kwargs)

    def reload(self) -> None:
        self._settings = get_settings()

    def as_dict(self) -> Dict[str, Any]:
        return self._settings.copy()

    def to_json(self) -> str:
        import json
        return json.dumps(self._settings, default=str, indent=2)

    def __repr__(self) -> str:
        return f"Settings({self._settings})"

    def __str__(self) -> str:
        return f"Settings with {len(self._settings)} configuration items"


# Create a singleton instance for easy importing
settings = Settings()


# ============================================
# Helper Functions
# ============================================

def is_development() -> bool:
    return os.getenv("ENV", "development").lower() in ["development", "dev", "local"]


def is_production() -> bool:
    return os.getenv("ENV", "development").lower() in ["production", "prod"]


def is_testing() -> bool:
    return os.getenv("ENV", "development").lower() in ["testing", "test"]


def get_env() -> str:
    return os.getenv("ENV", "development").lower()


def get_default_languages() -> List[str]:
    return settings.default_languages