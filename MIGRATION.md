# Direct connections migration

**Status:** The application now uses direct OAuth and manual import paths. Users must reconnect their provider accounts. Automatic folder sync, production webhook subscriptions and the recovery UI are not ready; no provider flow has yet been verified with a live account.

## Provider setup

Configure secrets in the API environment; do not commit them. The example values and local callback ports are in `apps/api/.env.example`. Register each callback URI exactly as configured, and replace localhost with the public API origin for deployed environments.

| Provider | API settings | Local callback |
| --- | --- | --- |
| Google Drive | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | `http://localhost:8001/api/v1/connections/oauth/google-drive/callback` |
| OneDrive Personal | `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET`, `MICROSOFT_OAUTH_REDIRECT_URI` | `http://localhost:8001/api/v1/connections/oauth/onedrive/callback` |
| Notion | `NOTION_OAUTH_CLIENT_ID`, `NOTION_OAUTH_CLIENT_SECRET`, `NOTION_OAUTH_REDIRECT_URI` | `http://localhost:8001/api/v1/connections/notion-direct/callback` |

Set `PROVIDER_TOKEN_ENCRYPTION_KEY` to the existing 32-byte URL-safe base64 key and set `WEB_APP_ORIGIN` to the trusted frontend origin. Replacing the encryption key without re-encrypting stored credentials makes them unreadable. Configure the Google Picker browser API key for the deployed web origin, and enable the Google Picker API for the matching project.

Google currently requests `drive.file`. Test folder visibility and complete any required verification before enabling automatic folder sync. Microsoft sign-in is limited to personal accounts and requests `Files.Read` and `offline_access` with identity scopes. Configure the Notion public OAuth integration with read-only capabilities.

## Database and cutover

Migrations 013 through 017 are applied to the Neon development branch only. Migration 017 renames saved-item provider identifiers without deleting imported items; run it before deploying the direct import code to another database. Conflicting old and new identifiers remain untouched for manual reconciliation. Test migrations and the complete connect, import, sync, recovery, reconnect and disconnect flows before applying them to production.

Ask users to reconnect each provider. Saved items and their external-ID mappings are retained so imports do not duplicate. Preserve content on access loss. Disconnect removes locally stored tokens, pauses registered sync roots and keeps imported content. Google and Notion revocation is attempted on a best-effort basis; Microsoft users may also remove the app's permission in their Microsoft account. Confirm webhook and polling operation, retention behavior and monitoring before enabling sync.

The endpoints `/api/v1/webhooks/google-drive`, `/api/v1/webhooks/onedrive`, and `/api/v1/webhooks/notion` contain notification validation and enqueueing logic. They do not create or renew subscriptions, and there is no deployed sync worker or registered provider adapter yet. Do not advertise automatic sync based on those endpoints alone.

For the Notion webhook setup, generate a random secret of at least 32 characters and set `NOTION_WEBHOOK_BOOTSTRAP_SECRET` on the API. Register the HTTPS webhook URL with `?setup=<secret>`. Make sure the reverse proxy does not log query strings. Notion sends its verification token to that URL; the API encrypts it using the provider encryption key. In a private terminal on the API host, run `python scripts/show_notion_webhook_token.py` from `apps/api` and paste the result into Notion's verification form. Do not paste the token into chat or logs. The first stored token cannot be replaced through the webhook; plan a controlled rotation before recreating the subscription. Live setup and delivery verification remain outstanding.
