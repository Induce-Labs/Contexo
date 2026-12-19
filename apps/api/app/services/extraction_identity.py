"""Canonical, owner-scoped extraction identity helpers.

Hashes here are deterministic identifiers, not proof that a provider processed
the referenced bytes. Callers must only create verified manifests after bytes
and immutable object references have been verified locally.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
import shutil
from typing import Any


FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"
RECIPE_KEY_ALGORITHM = "sha256-canonical-json-v1"


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize JSON values in a stable form for hashes stored in Postgres."""
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def build_recipe_manifest(
    *,
    extraction_type: str,
    provider: str,
    method: str,
    configuration: Mapping[str, Any],
    limits: Mapping[str, Any],
    model_versions: Mapping[str, str | None] | None = None,
    recipe_version: str = "1",
) -> dict[str, Any]:
    """Build the complete recipe key input, including all result-changing settings."""
    if not extraction_type.strip() or not provider.strip() or not method.strip():
        raise ValueError("extraction type, provider, and method are required")
    return {
        "recipe_version": recipe_version,
        "extraction_type": extraction_type.strip().lower(),
        "provider": provider.strip().lower(),
        "method": method.strip(),
        "configuration": dict(configuration),
        "limits": dict(limits),
        "model_versions": dict(model_versions or {}),
    }


def recipe_key(manifest: Mapping[str, Any]) -> str:
    """Hash provider, method, config, limits and model versions as one recipe."""
    return _sha256(manifest)


def recipe_for_input(extraction_type: str, source_url: str | None) -> dict[str, Any]:
    """Return the current extraction recipe, including settings that affect output."""
    if extraction_type == "text":
        return build_recipe_manifest(extraction_type="text",provider="local",method="saved-text-snapshot-v1",
                                     configuration={"preserve_context":True},limits={})
    if extraction_type in {"document", "image"}:
        return build_recipe_manifest(
            extraction_type=extraction_type,
            provider="local",
            method="local-document-structure-v3" if extraction_type == "document" else "local-image-ocr-v3",
            configuration={
                "pdf_native_text": True,
                "ocr_language": "eng",
                "tesseract_psm": 6,
                "ocr_confidence_min": 35,
                "pdf_table_extraction": True,
                "image_no_text_result": "nothing_to_extract",
            },
            limits={"max_upload_bytes": 25_000_000, "ocr_page_timeout_seconds": 180},
            model_versions=_local_runtime_versions(),
        )

    from urllib.parse import urlparse

    host = (urlparse(source_url or "").hostname or "").lower().removeprefix("www.")
    configuration: dict[str, Any]
    limits: dict[str, Any] = {"max_cost_usd_per_call": "0.50", "request_timeout_seconds": 90}
    if extraction_type == "webpage":
        method = "web.scrape"
        configuration = {"formats": ["markdown","html"], "onlyMainContent": True,"blockAds":True,
                         "excludeTags":["nav","footer","aside"],"requireFields":["statusCode","contentType"]}
    elif extraction_type == "social_post":
        method = "linkedin.post" if host.endswith("linkedin.com") else "twitter.tweet" if host in {"x.com", "twitter.com"} else "instagram.post"
        configuration = {"transcript_max_items": 1, "transcript_timeout_seconds": 35}
    elif extraction_type == "social_profile":
        if host.endswith("linkedin.com"):
            method = "linkedin.profile+linkedin.profile_posts_full"
            configuration = {"profile_sku": "linkedin.profile", "posts_sku": "linkedin.profile_posts_full", "posts_limit": 20}
        elif host in {"x.com", "twitter.com"}:
            method = "twitter.profile+twitter.user_posts"
            configuration = {"profile_sku": "twitter.profile", "posts_sku": "twitter.user_posts", "posts_limit": 20}
        else:
            method = "instagram.profile+instagram.user_posts"
            configuration = {"profile_sku": "instagram.profile", "posts_sku": "instagram.user_posts", "posts_limit": 20,
                             "transcript_sku": "instagram.reel_transcript", "transcript_max_reels": 5,
                             "transcript_timeout_seconds": 35}
        limits.update({"posts_limit": 20, "transcript_max_reels": 5})
    else:
        raise ValueError(f"unsupported extraction type: {extraction_type}")
    return build_recipe_manifest(
        extraction_type=extraction_type,
        provider="anyapi",
        method=method,
        configuration=configuration,
        limits=limits,
        model_versions={"provider_api": "v1", "provider_processor": "unknown"},
        recipe_version="2",
    )


def input_fingerprint(
    *,
    provenance_status: str,
    source_url: str | None,
    provider: str | None,
    provider_version: str | None,
    content_type: str,
    objects: Sequence[Mapping[str, Any]],
) -> str | None:
    """Return an exact-input fingerprint or `None` when the input is not proven.

    Every object must provide a digest and either a provider object version or a
    content-addressed immutable key. Provider request metadata alone never
    qualifies as a verified input.
    """
    if provenance_status != "verified" or not objects:
        return None

    normalized_objects: list[dict[str, Any]] = []
    for obj in sorted(objects, key=lambda item: item.get("ordinal", -1)):
        algorithm = obj.get("hash_algorithm")
        digest = obj.get("content_hash")
        mime_type = obj.get("mime_type")
        byte_size = obj.get("byte_size")
        object_key = obj.get("object_key")
        object_version = obj.get("object_version")
        content_addressed = obj.get("content_addressed") is True

        if (
            not isinstance(algorithm, str)
            or not algorithm.strip()
            or not isinstance(digest, str)
            or not digest.strip()
            or not isinstance(mime_type, str)
            or not mime_type.strip()
            or not isinstance(byte_size, int)
            or isinstance(byte_size, bool)
            or byte_size < 0
            or not isinstance(object_key, str)
            or not object_key.strip()
            or (not object_version and not content_addressed)
        ):
            return None

        normalized_objects.append(
            {
                "ordinal": obj.get("ordinal", len(normalized_objects)),
                "hash_algorithm": algorithm.strip().lower(),
                "content_hash": digest.strip().lower(),
                "mime_type": mime_type.strip().lower(),
                "byte_size": byte_size,
                "object_version": object_version,
                "content_addressed": content_addressed,
            }
        )

    return _sha256(
        {
            "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
            "source_url": source_url,
            "provider": provider,
            "provider_version": provider_version,
            "content_type": content_type,
            "objects": normalized_objects,
        }
    )


def is_reuse_eligible(*, provenance_status: str, fingerprint: str | None, recipe: str | None) -> bool:
    """Unknown or provider-unverified inputs must never enter reuse lookup."""
    return provenance_status == "verified" and bool(fingerprint) and bool(recipe)


def _local_runtime_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for package in ("pypdf", "pdfplumber", "olefile"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "unavailable"
    configured = __import__("os").environ.get("TESSERACT_CMD", "").strip().strip('"')
    executable = configured if configured and Path(configured).is_file() else shutil.which(configured or "tesseract")
    if executable:
        try:
            result = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=2, check=False)
            versions["tesseract"] = result.stdout.splitlines()[0].strip() if result.returncode == 0 and result.stdout else "unavailable"
        except (OSError, subprocess.TimeoutExpired):
            versions["tesseract"] = "unavailable"
    else:
        versions["tesseract"] = "unavailable"
    versions["local_parser_recipe"] = "document-structure-v3"
    return versions


def recipe_supports_safe_reuse(manifest: Mapping[str, Any]) -> bool:
    """Unknown execution/model versions cannot prove result equivalence."""
    versions = manifest.get("model_versions")
    return isinstance(versions, Mapping) and bool(versions) and all(
        isinstance(value, str) and value.strip()
        and value.strip().casefold() not in {"unknown", "unavailable", "unversioned"}
        for value in versions.values()
    )
