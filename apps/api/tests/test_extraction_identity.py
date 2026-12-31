import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from app.services.extraction_identity import (
    FINGERPRINT_ALGORITHM,
    LOCAL_PROCESSING_VERSION,
    build_recipe_manifest,
    input_fingerprint,
    is_reuse_eligible,
    recipe_for_input,
    recipe_key,
    recipe_supports_safe_reuse,
)

API = Path(__file__).resolve().parents[1]
# The parser versions each processing version stands for. Changing a pin means raising LOCAL_PROCESSING_VERSION
# and adding its entry here.
PARSERS = {"1": {"pypdf==6.21.4", "pdfplumber==0.11.11", "olefile==0.47"}}


def _verified_objects():
    return [
        {
            "ordinal": 0,
            "storage_provider": "neon",
            "bucket": "assets",
            "object_key": "sha256/abc123",
            "object_version": "generation-7",
            "mime_type": "Application/PDF",
            "byte_size": 1200,
            "hash_algorithm": "SHA256",
            "content_hash": "ABC123",
        }
    ]


def test_recipe_key_covers_provider_method_config_limits_and_model_versions():
    base = build_recipe_manifest(
        extraction_type="document",
        provider="local",
        method="pdf-text-v1",
        configuration={"ocr": True},
        limits={"pages": 100},
        model_versions={"ocr": "tesseract-5.4"},
    )
    assert recipe_key(base) == recipe_key(dict(reversed(list(base.items()))))

    changed_limit = build_recipe_manifest(
        extraction_type="document",
        provider="local",
        method="pdf-text-v1",
        configuration={"ocr": True},
        limits={"pages": 101},
        model_versions={"ocr": "tesseract-5.4"},
    )
    changed_model = build_recipe_manifest(
        extraction_type="document",
        provider="local",
        method="pdf-text-v1",
        configuration={"ocr": True},
        limits={"pages": 100},
        model_versions={"ocr": "tesseract-5.5"},
    )
    assert recipe_key(base) != recipe_key(changed_limit)
    assert recipe_key(base) != recipe_key(changed_model)


def test_input_fingerprint_covers_source_version_and_exact_object_content():
    common = {
        "provenance_status": "verified",
        "source_url": "https://example.com/a.pdf",
        "provider": "drive",
        "provider_version": "v1",
        "content_type": "pdf",
        "objects": _verified_objects(),
    }
    baseline = input_fingerprint(**common)
    assert baseline
    assert len(baseline) == 64

    changed_source = input_fingerprint(**{**common, "source_url": "https://example.com/b.pdf"})
    changed_version = input_fingerprint(**{**common, "provider_version": "v2"})
    changed_object = _verified_objects()
    changed_object[0]["content_hash"] = "fedcba"
    changed_bytes = input_fingerprint(**{**common, "objects": changed_object})
    assert baseline != changed_source
    assert baseline != changed_version
    assert baseline != changed_bytes


def test_unverified_or_incomplete_inputs_never_get_reusable_fingerprint():
    assert input_fingerprint(
        provenance_status="provider_unverified",
        source_url="https://example.com",
        provider="anyapi",
        provider_version=None,
        content_type="webpage",
        objects=[],
    ) is None
    incomplete = _verified_objects()
    incomplete[0]["object_version"] = None
    incomplete[0]["content_addressed"] = False
    assert input_fingerprint(
        provenance_status="verified",
        source_url="https://example.com",
        provider="local",
        provider_version=None,
        content_type="image",
        objects=incomplete,
    ) is None
    assert not is_reuse_eligible(provenance_status="provider_unverified", fingerprint="known", recipe="known")
    assert not is_reuse_eligible(provenance_status="verified", fingerprint=None, recipe="known")
    assert is_reuse_eligible(provenance_status="verified", fingerprint="known", recipe="known")
    assert FINGERPRINT_ALGORITHM == "sha256-canonical-json-v1"


@pytest.mark.parametrize("extraction_type", ["document", "image"])
def test_local_recipe_does_not_depend_on_the_machine_that_writes_it(monkeypatch, extraction_type):
    """The API writes the recipe and has no Tesseract; another service reads the file."""
    def not_allowed(*_args, **_kwargs):
        raise AssertionError("the recipe must not inspect this machine")
    monkeypatch.setattr(shutil, "which", not_allowed)
    monkeypatch.setattr(subprocess, "run", not_allowed)
    manifest = recipe_for_input(extraction_type, None)
    assert manifest["model_versions"] == {"local_processing": LOCAL_PROCESSING_VERSION}
    assert recipe_supports_safe_reuse(manifest)


def test_parser_pins_match_the_processing_version():
    expected = PARSERS[LOCAL_PROCESSING_VERSION]
    assert expected <= set((API / "requirements.txt").read_text(encoding="utf-8").split())
    assert expected <= set(tomllib.loads((API / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"])
