"""Application settings loaded from environment variables."""

from functools import lru_cache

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
    api_prefix: str = "/api/v1"
    nango_secret_key_dev: str | None = Field(default=None, alias="NANGO_SECRET_KEY_DEV", repr=False)
    nango_google_drive_integration_id: str = Field(default="google-drive", alias="NANGO_GOOGLE_DRIVE_INTEGRATION_ID")
    nango_onedrive_integration_id: str = Field(default="one-drive-personal", alias="NANGO_ONEDRIVE_INTEGRATION_ID")
    nango_onedrive_account_type: str = Field(default="personal", alias="NANGO_ONEDRIVE_ACCOUNT_TYPE")
    nango_notion_integration_id: str = Field(default="notion", alias="NANGO_NOTION_INTEGRATION_ID")

    # Comma-separated origins for the web app and extension local origins.
    cors_origins: str = Field(
        default="http://localhost:3000",
        alias="CORS_ORIGINS",
    )

    # Database and auth are required for protected features; optional at boot
    # so the health endpoint can run before Neon is provisioned.
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    neon_auth_base_url: str | None = Field(default=None, alias="NEON_AUTH_BASE_URL")
    neon_auth_jwks_url: str | None = Field(default=None, alias="NEON_AUTH_JWKS_URL")
    provider_token_encryption_key: str | None = Field(
        default=None, alias="PROVIDER_TOKEN_ENCRYPTION_KEY"
    )
    web_app_origin: str = Field(default="http://localhost:3000", alias="WEB_APP_ORIGIN")
    google_oauth_client_id: str | None = Field(default=None, alias="GOOGLE_OAUTH_CLIENT_ID")
    google_oauth_client_secret: str | None = Field(default=None, alias="GOOGLE_OAUTH_CLIENT_SECRET")
    google_oauth_redirect_uri: str | None = Field(default=None, alias="GOOGLE_OAUTH_REDIRECT_URI")
    microsoft_oauth_client_id: str | None = Field(default=None, alias="MICROSOFT_OAUTH_CLIENT_ID")
    microsoft_oauth_client_secret: str | None = Field(default=None, alias="MICROSOFT_OAUTH_CLIENT_SECRET")
    microsoft_oauth_redirect_uri: str | None = Field(default=None, alias="MICROSOFT_OAUTH_REDIRECT_URI")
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
