"""Apply a versioned SQL migration file using DATABASE_URL. Never prints the URL."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
load_dotenv(ROOT / ".env")

# The development ledger reflects the original filename before these files
# were renumbered. Treat the observed aliases as the same migration identity.
LEGACY_VERSION_ALIASES = {
    "023_import_jobs": "018_import_jobs",
    "025_document_extractions": "023_document_extractions",
    "026_document_extraction_search": "024_document_extraction_search",
    "027_backfill_space_documents": "025_backfill_space_documents",
    "028_image_extractions": "026_image_extractions",
}


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _remove_transaction_wrapper(sql: str) -> str:
    """Let the runner commit migration SQL and its artifact hash atomically."""
    body = re.sub(r"^\s*BEGIN\s*;", "", sql, count=1, flags=re.IGNORECASE)
    body = re.sub(r";\s*COMMIT\s*;\s*$", ";", body, count=1, flags=re.IGNORECASE)
    return body


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "migration",
        type=Path,
        help="Path to SQL migration relative to repo root or absolute",
    )
    parser.add_argument(
        "--unpooled",
        action="store_true",
        help="Use DATABASE_URL_UNPOOLED from apps/api/.env for schema migrations",
    )
    args = parser.parse_args()

    migration_path = args.migration
    if not migration_path.is_absolute():
        migration_path = REPO / migration_path
    if not migration_path.is_file():
        print(f"Migration not found: {migration_path}", file=sys.stderr)
        sys.exit(1)

    url = None
    if args.unpooled:
        url = os.environ.get("DATABASE_URL_UNPOOLED") or dotenv_values(ROOT / ".env").get("DATABASE_URL_UNPOOLED")
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is missing", file=sys.stderr)
        sys.exit(1)

    sql_bytes = migration_path.read_bytes()
    sql = _remove_transaction_wrapper(sql_bytes.decode("utf-8"))
    source_digest = _sha256(sql_bytes)
    execution_digest = _sha256(sql.encode("utf-8"))
    version = migration_path.stem

    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'schema_migrations'
                """
            )
            has_bookkeeping = cur.fetchone() is not None
            if has_bookkeeping:
                cur.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = %s",
                    (version,),
                )
                if cur.fetchone() is not None:
                    # Check for the artifact table separately because a legacy
                    # baseline predates checksum recording.
                    cur.execute(
                        """SELECT 1 FROM information_schema.tables
                           WHERE table_schema='public' AND table_name='schema_migration_artifacts'"""
                    )
                    has_artifacts = cur.fetchone() is not None
                    if has_artifacts:
                        cur.execute(
                            "SELECT source_sha256,execution_sha256 FROM schema_migration_artifacts WHERE version=%s",
                            (version,),
                        )
                        artifact = cur.fetchone()
                        if artifact:
                            if artifact[0].strip() != source_digest:
                                print(f"source_checksum_mismatch={version}", file=sys.stderr)
                                sys.exit(2)
                            if artifact[1] and artifact[1].strip() != execution_digest:
                                print(f"checksum_mismatch={version}", file=sys.stderr)
                                sys.exit(2)
                            if artifact[1]:
                                print(f"already_applied_verified={version}")
                            else:
                                print(f"already_applied_execution_checksum_unknown={version}")
                        else:
                            print(f"already_applied_execution_checksum_unknown={version}")
                    else:
                        print(f"already_applied_execution_checksum_unknown={version}")
                    return

                alias = LEGACY_VERSION_ALIASES.get(version)
                if alias:
                    cur.execute("SELECT 1 FROM schema_migrations WHERE version=%s", (alias,))
                    if cur.fetchone() is not None:
                        print(f"already_applied_legacy_alias={version}:{alias}")
                        return

                if version == "020_social_platform_extractions":
                    cur.execute(
                        """SELECT EXISTS (
                               SELECT 1 FROM schema_migrations
                               WHERE version IN ('023_document_extractions','026_image_extractions','028_image_extractions')
                           ) OR EXISTS (
                               SELECT 1 FROM item_extractions WHERE extraction_type IN ('document','image')
                           )"""
                    )
                    if cur.fetchone()[0]:
                        print(
                            "refusing_to_replay_020_over_newer_extraction_schema",
                            file=sys.stderr,
                        )
                        sys.exit(2)

            cur.execute(sql)

            cur.execute(
                """SELECT 1 FROM information_schema.tables
                   WHERE table_schema='public' AND table_name='schema_migration_artifacts'"""
            )
            if cur.fetchone() is not None:
                cur.execute(
                    """
                    INSERT INTO schema_migration_artifacts
                        (version,source_file,source_sha256,execution_sha256,provenance_status,execution_recorded_at)
                    VALUES (%s,%s,%s,%s,'applied_from_file',now())
                    ON CONFLICT (version) DO UPDATE
                    SET source_file=EXCLUDED.source_file,
                        source_sha256=EXCLUDED.source_sha256,
                        execution_sha256=EXCLUDED.execution_sha256,
                        provenance_status='applied_from_file',
                        execution_recorded_at=now()
                    WHERE schema_migration_artifacts.provenance_status='source_recovered_execution_unknown'
                      AND schema_migration_artifacts.execution_sha256 IS NULL
                    """,
                    (version, str(migration_path.relative_to(REPO)).replace("\\", "/"), source_digest, execution_digest),
                )

            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name
                """
            )
            tables = [row[0] for row in cur.fetchall()]
            print(f"applied={version}")
            print(f"source_sha256={source_digest}")
            print(f"execution_sha256={execution_digest}")
            print("public_tables=" + ",".join(tables))
            print(f"neon_branch_env={os.environ.get('NEON_BRANCH', 'unknown')}")


if __name__ == "__main__":
    main()
