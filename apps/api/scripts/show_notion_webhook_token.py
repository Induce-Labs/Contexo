"""Run locally in a private terminal to retrieve Notion's verification token.

Do not capture, paste into chat, or send the output to a log collector.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import get_connection
from app.core.provider_secrets import decrypt_provider_credentials


def main() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT encrypted_payload FROM notion_webhook_secret WHERE id=true")
        row = cur.fetchone()
    if not row:
        raise SystemExit("No Notion verification token has been received.")
    print(decrypt_provider_credentials(row["encrypted_payload"])["verification_token"])


if __name__ == "__main__":
    main()
