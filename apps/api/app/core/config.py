"""Application settings loaded from environment variables."""

from functools import lru_cache
import re
from datetime import datetime
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Server-side configuration. Secrets must never be exposed to clients."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Contexo API"
    environment: str = Field(default="development", alias="ENVIRONMENT")
    debug: bool = Field(default=False, alias="DEBUG")
    staging_test_subjects: str = Field(default="", alias="STAGING_TEST_SUBJECTS", repr=False)
    staging_existing_owner_subjects: str = Field(default="", alias="STAGING_EXISTING_OWNER_SUBJECTS", repr=False)
    staging_owner_created_after: datetime | None = Field(default=None, alias="STAGING_OWNER_CREATED_AFTER")
    hosted_development_providers: bool = Field(default=False, alias="HOSTED_DEVELOPMENT_PROVIDERS")
    hosted_new_accounts: bool = Field(default=False, alias="HOSTED_NEW_ACCOUNTS")
    api_prefix: str = "/api/v1"

    # Comma-separated origins for the web app and extension local origins.
    cors_origins: str = Field(
        default="http://localhost:3000",
        alias="CORS_ORIGINS",
    )

    # Database and auth are required for protected features; optional at boot
    # so the health endpoint can run before Neon is provisioned.
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    database_api_url: str | None = Field(default=None, alias="DATABASE_API_URL")
    database_worker_url: str | None = Field(default=None, alias="DATABASE_WORKER_URL")
    extraction_dispatcher_database_url: str | None = Field(default=None, alias="EXTRACTION_DISPATCHER_DATABASE_URL", repr=False)
    extraction_processor_database_url: str | None = Field(default=None, alias="EXTRACTION_PROCESSOR_DATABASE_URL", repr=False)
    extraction_events_database_url: str | None = Field(default=None, alias="EXTRACTION_EVENTS_DATABASE_URL", repr=False)
    derivation_database_url: str | None = Field(default=None, alias="DERIVATION_DATABASE_URL", repr=False)
    rls_enabled: bool = Field(default=False, alias="RLS_ENABLED")
    # "poll" is the previous behaviour. "event" uses private wake-ups (app/services/wakeup.py).
    worker_dispatch_mode: Literal["poll", "event"] = Field(default="poll", alias="WORKER_DISPATCH_MODE")
    worker_wake_token: str | None = Field(default=None, alias="WORKER_WAKE_TOKEN", repr=False)
    worker_wake_host: str = Field(default="::", alias="WORKER_WAKE_HOST")
    worker_wake_port: int = Field(default=8081, alias="WORKER_WAKE_PORT")
    dispatcher_wake_url: str | None = Field(default=None, alias="DISPATCHER_WAKE_URL")
    derivation_wake_url: str | None = Field(default=None, alias="DERIVATION_WAKE_URL")
    # Event-mode monitoring. The webhook (Slack or Discord style) is optional and receives counts only.
    # Stall: work is ready, nothing is running and no worker has claimed or finished a job this long.
    worker_extraction_stall_seconds: int = Field(default=900, ge=60, alias="WORKER_EXTRACTION_STALL_SECONDS")
    worker_indexing_stall_seconds: int = Field(default=600, ge=60, alias="WORKER_INDEXING_STALL_SECONDS")
    # Backstop for a queue that moves but never catches up.
    worker_extraction_max_age_seconds: int = Field(default=21600, ge=60, alias="WORKER_EXTRACTION_MAX_AGE_SECONDS")
    worker_indexing_max_age_seconds: int = Field(default=21600, ge=60, alias="WORKER_INDEXING_MAX_AGE_SECONDS")
    # Extraction renews its lease every 30 s. Indexing renews per batch, so only its lease expiry counts.
    worker_extraction_heartbeat_seconds: int = Field(default=180, ge=90, alias="WORKER_EXTRACTION_HEARTBEAT_SECONDS")
    worker_alert_webhook_url: str | None = Field(default=None, alias="WORKER_ALERT_WEBHOOK_URL", repr=False)
    # Neon sleeps after 5 idle minutes by default, so 300 or less would keep it awake.
    worker_recovery_seconds: int = Field(default=600, ge=60, alias="WORKER_RECOVERY_SECONDS")
    # Off: no timed Drive/Notion checks, so an idle database can sleep. Opening a folder or page,
    # and "Check now", still check.
    sync_background_checks_enabled: bool = Field(default=True, alias="SYNC_BACKGROUND_CHECKS_ENABLED")
    neon_auth_base_url: str | None = Field(default=None, alias="NEON_AUTH_BASE_URL")
    neon_auth_jwks_url: str | None = Field(default=None, alias="NEON_AUTH_JWKS_URL")

    # First-party apps (coLift) calling the REST API with OAuth access tokens. Off while unset.
    rest_oauth_audience: str | None = Field(default=None, alias="REST_OAUTH_AUDIENCE")
    rest_oauth_client_ids: str = Field(default="", alias="REST_OAUTH_CLIENT_IDS")

    @property
    def self_hosted_auth(self) -> bool:
        return self.neon_auth_base_url == "https://contexo-seven.vercel.app/api/auth-prototype"
    provider_token_encryption_key: str | None = Field(
        default=None, alias="PROVIDER_TOKEN_ENCRYPTION_KEY"
    )
    web_app_origin: str = Field(default="http://localhost:3000", alias="WEB_APP_ORIGIN")
    google_oauth_client_id: str | None = Field(default=None, alias="GOOGLE_OAUTH_CLIENT_ID")
    google_oauth_client_secret: str | None = Field(default=None, alias="GOOGLE_OAUTH_CLIENT_SECRET")
    google_oauth_redirect_uri: str | None = Field(default=None, alias="GOOGLE_OAUTH_REDIRECT_URI")
    notion_oauth_client_id: str | None = Field(default=None, alias="NOTION_OAUTH_CLIENT_ID")
    notion_oauth_client_secret: str | None = Field(default=None, alias="NOTION_OAUTH_CLIENT_SECRET", repr=False)
    notion_oauth_redirect_uri: str | None = Field(default=None, alias="NOTION_OAUTH_REDIRECT_URI")
    notion_webhook_bootstrap_secret: str | None = Field(default=None, alias="NOTION_WEBHOOK_BOOTSTRAP_SECRET", repr=False)
    # Off until consent, deletion and privacy-policy blockers are resolved (docs/features/telegram.md).
    telegram_enabled: bool = Field(default=False, alias="TELEGRAM_ENABLED")
    telegram_bot_token: str | None = Field(default=None, alias="TELEGRAM_BOT_TOKEN", repr=False)
    telegram_webhook_secret: str | None = Field(default=None, alias="TELEGRAM_WEBHOOK_SECRET", repr=False)
    telegram_bot_username: str | None = Field(default=None, alias="TELEGRAM_BOT_USERNAME")
    anyapi_api_key: str | None = Field(default=None, alias="ANYAPI_API_KEY", repr=False)
    openrouter_api_key: str | None = Field(default=None, alias="OPENROUTER_API_KEY", repr=False)
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY", repr=False)
    embedding_provider: str = Field(default="openrouter", alias="EMBEDDING_PROVIDER")
    embedding_model: str = Field(default="openai/text-embedding-3-small", alias="EMBEDDING_MODEL")
    embedding_dimensions: int = Field(default=1536, alias="EMBEDDING_DIMENSIONS")
    embedding_version: str = Field(default="openrouter-v1", alias="EMBEDDING_VERSION")
    brain_concept_model: str = Field(default="openai/gpt-4o-mini", alias="BRAIN_CONCEPT_MODEL")
    # Second off switch for the Brain worker, besides brain_settings.processing_enabled in the database.
    brain_provider_calls_enabled: bool = Field(default=False, alias="BRAIN_PROVIDER_CALLS_ENABLED")
    brain_page_size: int = Field(default=100, ge=1)
    brain_max_page_size: int = Field(default=500, ge=1)
    brain_search_size: int = Field(default=30, ge=1)
    brain_unified_graph: bool = Field(default=False, alias="BRAIN_UNIFIED_GRAPH")
    retrieval_semantic_threshold: float = Field(default=0.48, ge=0, le=1, alias="RETRIEVAL_SEMANTIC_THRESHOLD")
    retrieval_lexical_weight: float = Field(default=1, gt=0, le=10, alias="RETRIEVAL_LEXICAL_WEIGHT")
    retrieval_semantic_weight: float = Field(default=1, gt=0, le=10, alias="RETRIEVAL_SEMANTIC_WEIGHT")
    retrieval_candidate_limit: int = Field(default=40, ge=20, le=100, alias="RETRIEVAL_CANDIDATE_LIMIT")
    retrieval_passage_chars: int = Field(default=1200, ge=100, le=3000, alias="RETRIEVAL_PASSAGE_CHARS")
    retrieval_response_chars: int = Field(default=6000, ge=500, le=20000, alias="RETRIEVAL_RESPONSE_CHARS")
    retrieval_expansion_chars: int = Field(default=3500, ge=500, le=10000, alias="RETRIEVAL_EXPANSION_CHARS")
    retrieval_rerank_enabled: bool = Field(default=False, alias="RETRIEVAL_RERANK_ENABLED")
    retrieval_rerank_model: str = Field(default="cohere/rerank-5-pro", alias="RETRIEVAL_RERANK_MODEL")
    retrieval_rerank_threshold: float = Field(default=0.35, ge=0, le=1, alias="RETRIEVAL_RERANK_THRESHOLD")
    mcp_enabled: bool = Field(default=False, alias="MCP_ENABLED")
    mcp_oauth_enabled: bool = Field(default=False, alias="MCP_OAUTH_ENABLED")
    mcp_public_url: str | None = Field(default=None, alias="MCP_PUBLIC_URL")
    neon_storage_endpoint: str | None = Field(default=None, alias="NEON_STORAGE_ENDPOINT")
    neon_storage_region: str = Field(default="aws-ap-southeast-1", alias="NEON_STORAGE_REGION")
    neon_storage_access_key_id: str | None = Field(
        default=None, alias="NEON_STORAGE_ACCESS_KEY_ID"
    )
    neon_storage_secret_access_key: str | None = Field(
        default=None, alias="NEON_STORAGE_SECRET_ACCESS_KEY"
    )
    neon_storage_bucket: str | None = Field(default=None, alias="NEON_STORAGE_BUCKET")
    neon_storage_documents_bucket: str = Field(default="documents", alias="NEON_STORAGE_DOCUMENTS_BUCKET")
    neon_storage_presign_ttl_seconds: int = Field(
        default=900,
        alias="NEON_STORAGE_PRESIGN_TTL_SECONDS",
        ge=60,
        le=3600,
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_staging(self) -> bool:
        return self.environment.strip().lower() == "staging"

    @property
    def provider_integrations_enabled(self) -> bool:
        return not self.is_staging or self.hosted_development_providers

    @property
    def staging_prototype_issuer(self) -> str | None:
        """The hosted staging test sign-in. Live also runs as "staging", but with another address."""
        issuer = "https://contexo-staging.vercel.app/api/auth-prototype"
        return issuer if self.is_staging and self.neon_auth_base_url == issuer else None

    def permits_staging_subject(self, subject: str) -> bool:
        return subject in self.staging_subjects or bool(
            self.staging_prototype_issuer
            and re.fullmatch(r"stg_ba_[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", subject))

    @property
    def staging_subjects(self) -> set[str]:
        synthetic = {value.strip() for value in self.staging_test_subjects.split(",") if value.strip()}
        return synthetic | self.staging_existing_owners

    @property
    def staging_existing_owners(self) -> set[str]:
        if not self.is_staging:
            return set()
        return {value.strip() for value in self.staging_existing_owner_subjects.split(",") if value.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
