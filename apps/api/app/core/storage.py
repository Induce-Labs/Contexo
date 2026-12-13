"""Neon Object Storage client helpers (S3-compatible)."""

from __future__ import annotations

import re
from functools import lru_cache
from uuid import uuid4

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings
from app.core.errors import AppError

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class StorageNotConfiguredError(AppError):
    def __init__(self, missing_fields: list[str]) -> None:
        super().__init__(
            "Neon Object Storage is not configured",
            code="storage_not_configured",
            status_code=503,
            details={"missing_fields": missing_fields},
        )


class StorageOperationError(AppError):
    def __init__(self, message: str, *, details: dict[str, object] | None = None) -> None:
        super().__init__(
            message,
            code="storage_operation_failed",
            status_code=502,
            details=details or {},
        )


def _storage_settings() -> tuple[str, str, str, str, str, int]:
    settings = get_settings()
    required = {
        "NEON_STORAGE_ENDPOINT": settings.neon_storage_endpoint,
        "NEON_STORAGE_ACCESS_KEY_ID": settings.neon_storage_access_key_id,
        "NEON_STORAGE_SECRET_ACCESS_KEY": settings.neon_storage_secret_access_key,
        "NEON_STORAGE_BUCKET": settings.neon_storage_bucket,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise StorageNotConfiguredError(missing)
    return (
        str(settings.neon_storage_endpoint),
        str(settings.neon_storage_region),
        str(settings.neon_storage_access_key_id),
        str(settings.neon_storage_secret_access_key),
        str(settings.neon_storage_bucket),
        settings.neon_storage_presign_ttl_seconds,
    )


@lru_cache(maxsize=1)
def get_storage_client() -> BaseClient:
    endpoint, region, access_key, secret_key, _bucket, _ttl = _storage_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def get_storage_bucket() -> str:
    _endpoint, _region, _access_key, _secret, bucket, _ttl = _storage_settings()
    return bucket


def get_documents_bucket() -> str:
    return get_settings().neon_storage_documents_bucket


def asset_bucket(metadata: dict | None) -> str:
    return (metadata or {}).get("storage_bucket") or get_storage_bucket()


def get_presign_ttl_seconds() -> int:
    _endpoint, _region, _access_key, _secret, _bucket, ttl = _storage_settings()
    return ttl


def build_object_key(user_id: str, filename: str | None) -> str:
    suffix = "asset"
    if filename:
        cleaned = _SAFE_FILENAME_RE.sub("_", filename).strip("._-")
        if cleaned:
            suffix = cleaned[:80]
    return f"{user_id}/{uuid4()}-{suffix}"


def create_presigned_upload_url(
    *,
    client: BaseClient,
    bucket: str,
    object_key: str,
    mime_type: str | None,
    expires_in: int,
) -> str:
    params: dict[str, object] = {"Bucket": bucket, "Key": object_key}
    if mime_type:
        params["ContentType"] = mime_type
    try:
        return client.generate_presigned_url(
            "put_object",
            Params=params,
            ExpiresIn=expires_in,
            HttpMethod="PUT",
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError(
            "Failed to create upload URL",
            details={"bucket": bucket, "object_key": object_key, "error_type": type(exc).__name__},
        ) from exc


def create_presigned_download_url(
    *,
    client: BaseClient,
    bucket: str,
    object_key: str,
    expires_in: int,
) -> str:
    try:
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": object_key},
            ExpiresIn=expires_in,
            HttpMethod="GET",
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError(
            "Failed to create download URL",
            details={"bucket": bucket, "object_key": object_key, "error_type": type(exc).__name__},
        ) from exc
