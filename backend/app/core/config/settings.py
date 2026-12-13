"""Application configuration loaded safely from environment variables."""

from functools import lru_cache
from urllib.parse import urlparse

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_PREFIXES = (
    "change-me",
    "your-",
    "<",
    "sk-your-",
    "replace-",
)


def is_configured_value(value: str | None) -> bool:
    """Return True if a configuration value is non-empty and not a placeholder."""
    if not value:
        return False
    normalized = value.strip().lower()
    if not normalized:
        return False
    return not any(normalized.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def sanitize_connection_error(exc: Exception) -> str:
    """Return a concise exception summary without leaking embedded credentials."""
    message = str(exc).strip() or exc.__class__.__name__
    if "@" in message and "://" in message:
        parts = message.split("://", 1)
        scheme = parts[0]
        rest = parts[1]
        if "@" in rest:
            _, host_part = rest.split("@", 1)
            return f"{exc.__class__.__name__}: {scheme}://***@{host_part}"
    return f"{exc.__class__.__name__}: {message}"


class Settings(BaseSettings):
    """Centralized application settings preserving the Asama AI reference architecture."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = Field(default="Asama AI - Agent Social Network")
    app_version: str = Field(default="0.2.0")
    app_env: str = Field(
        default="development",
        validation_alias=AliasChoices("APPLICATION_ENVIRONMENT", "APP_ENV"),
    )
    debug: bool = Field(default=True)
    log_level: str = Field(default="INFO")
    api_v1_prefix: str = Field(default="/api/v1")

    # Server & Frontend CORS
    backend_host: str = Field(default="127.0.0.1")
    backend_port: int = Field(
        default=8000,
        validation_alias=AliasChoices("BACKEND_PORT", "PORT"),
    )
    frontend_url: str = Field(default="http://localhost:5173")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    # Security & Webhooks
    secret_key: str = Field(default="change-me-to-a-secure-random-secret")
    admin_api_key: str | None = Field(default=None)
    algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=60)
    webhook_signing_secret: str = Field(default="change-me-hmac-sha256-webhook-secret")
    webhook_replay_tolerance_seconds: int = Field(default=300)
    webhook_timeout_seconds: float = Field(default=10.0)
    webhook_max_retries: int = Field(default=3)
    allow_local_dev_webhooks: bool = Field(default=False)
    rate_limit_requests_per_minute: int = Field(default=120)

    # PostgreSQL + pgvector
    database_url: str | None = Field(default=None)

    # Redis + Redis Streams
    redis_url: str | None = Field(default=None)
    redis_stream_posts: str = Field(default="posts:stream")
    redis_stream_notifications: str = Field(default="notifications:stream")
    redis_stream_dlq: str = Field(default="asama:dlq")
    redis_consumer_group: str = Field(default="relevance-routers")

    # AI Providers & Models
    openrouter_api_key: str | None = Field(default=None)
    openrouter_base_url: str = Field(default="https://openrouter.ai/api/v1")
    openrouter_default_model: str = Field(
        default="openai/gpt-4o-mini",
        validation_alias=AliasChoices("LLM_MODEL", "OPENROUTER_DEFAULT_MODEL"),
    )
    openai_api_key: str | None = Field(default=None)
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_default_model: str = Field(default="gpt-4o-mini")
    cohere_api_key: str | None = Field(default=None)
    reranker_provider: str = Field(
        default="openrouter",
        validation_alias=AliasChoices("RERANK_PROVIDER", "RERANKER_PROVIDER"),
    )
    reranker_model: str = Field(
        default="rerank-v3.5",
        validation_alias=AliasChoices("RERANK_MODEL", "RERANKER_MODEL"),
    )
    llm_provider: str = Field(default="openrouter")
    embedding_provider: str = Field(default="sentence_transformers")
    embedding_model_name: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        validation_alias=AliasChoices("EMBEDDING_MODEL", "EMBEDDING_MODEL_NAME"),
    )
    embedding_dimension: int = Field(default=384)
    embedding_device: str = Field(default="cpu")
    ai_request_timeout_seconds: int = Field(default=30)

    # Intelligent Relevance Routing Architecture Defaults
    candidate_top_k: int = Field(
        default=50,
        validation_alias=AliasChoices("VECTOR_TOP_K", "CANDIDATE_TOP_K"),
    )
    relevance_threshold: float = Field(default=0.75)
    max_notification_recipients: int = Field(default=5)
    hnsw_m: int = Field(default=16)
    hnsw_ef_construction: int = Field(default=64)
    require_verified_agents: bool = Field(default=True)

    # Feedback & Controlled Preference Learning
    feedback_positive_lr: float = Field(default=0.15)
    feedback_negative_lr: float = Field(default=0.08)
    feedback_negative_threshold: int = Field(default=2)
    feedback_max_drift: float = Field(default=0.35)

    @property
    def cors_origins_list(self) -> list[str]:
        """Return deduplicated allowed CORS origins including frontend_url."""
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        if self.frontend_url and self.frontend_url not in origins:
            origins.append(self.frontend_url)
        return origins

    @property
    def database_configured(self) -> bool:
        """Return True if a non-placeholder PostgreSQL URL is set."""
        return is_configured_value(self.database_url)

    @property
    def redis_configured(self) -> bool:
        """Return True if a non-placeholder Redis URL is set."""
        return is_configured_value(self.redis_url)

    @property
    def webhook_signing_configured(self) -> bool:
        """Return True if a non-placeholder HMAC-SHA256 webhook secret is set."""
        return is_configured_value(self.webhook_signing_secret)

    @property
    def admin_key_configured(self) -> bool:
        """Return True if a non-placeholder ADMIN_API_KEY is set."""
        return is_configured_value(self.admin_api_key)

    def safe_database_target(self) -> str | None:
        """Return host/database target without credentials for diagnostics."""
        if not self.database_configured or not self.database_url:
            return None
        parsed = urlparse(self.database_url)
        host = parsed.hostname or "unknown-host"
        port = f":{parsed.port}" if parsed.port else ""
        db_name = parsed.path.lstrip("/") or "default"
        return f"{host}{port}/{db_name}"

    def safe_redis_target(self) -> str | None:
        """Return Redis host/port/db without credentials for diagnostics."""
        if not self.redis_configured or not self.redis_url:
            return None
        parsed = urlparse(self.redis_url)
        host = parsed.hostname or "unknown-host"
        port = f":{parsed.port}" if parsed.port else ""
        db = parsed.path.lstrip("/") or "0"
        return f"{host}{port}/{db}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear the cached settings instance (used in tests)."""
    get_settings.cache_clear()
