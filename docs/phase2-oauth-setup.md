# Phase 2 provider OAuth setup

The API owns OAuth, exchanges authorization codes, validates the provider identity token, and stores credentials in `connected_account_secrets` encrypted with `PROVIDER_TOKEN_ENCRYPTION_KEY`. Google Drive authorization is separate from Contexo sign-in. Google Drive and Notion are the enabled providers; each user can have one connected account per provider.

## Local callback URLs

- Google Drive: `http://localhost:8000/api/v1/connections/oauth/google-drive/callback`
- Browser return: `http://localhost:3000/connections`

Register the callback URLs exactly in each provider's OAuth application. Configure the matching client ID, client secret, and callback URI in `apps/api/.env`. Set `WEB_APP_ORIGIN` to the trusted web origin and provide a 32-byte URL-safe base64 encryption key. OAuth remains unavailable until its provider credentials are configured. The Connections screen uses Google Picker with a short-lived access token; configure the browser Picker API key and restrict it to the web origin. The API's configured redirect may use a different local port than the examples above.

## Requested delegated scopes

- Google Drive account linking: `openid email profile https://www.googleapis.com/auth/drive.file`. File selection uses a separate OnePick request with only `drive.file`; Google grants access to the files selected in that flow. This scope does not authorize a broad listing of the user's entire Drive.

Account linking uses high-entropy one-time OAuth state, PKCE (S256), and a nonce. The callback consumes state once, validates the token signature, audience, issuer, and nonce, and never redirects with provider tokens or authorization codes. API access-log middleware removes query strings after request handling so OAuth callback codes, file IDs, and state are not retained in Uvicorn access logs; configure reverse proxies and external observability to redact callback query strings too. Provider refresh tokens remain server-side and encrypted. Notion setup and the exact local callback URIs are documented in [MIGRATION.md](../MIGRATION.md).

## Disconnect and reconnect

Disconnect stops Contexo from using the account and deletes its locally stored credentials while preserving imported Contexo content. Google token revocation is attempted best-effort; users can also remove Contexo from their Google account's third-party connections. Reconnecting the same provider account retains its saved scopes; a different account requires disconnecting first and clears old selection/checkpoint rows.

OAuth client secrets and encryption keys must remain server-side. Rotate the credential encryption key only with a planned decrypt-and-re-encrypt operation for stored credentials; changing it directly makes existing credentials unreadable.
