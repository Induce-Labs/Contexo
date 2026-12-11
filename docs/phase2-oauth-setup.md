# Phase 2 provider OAuth setup

The API owns OAuth, exchanges authorization codes, validates the provider identity token, and stores credentials in `connected_account_secrets` encrypted with `PROVIDER_TOKEN_ENCRYPTION_KEY`. Google Drive authorization is separate from Contexo sign-in. Only Google Drive and OneDrive are enabled in the initial UI; each user can have one connected account per provider.

## Local callback URLs

- Google Drive: `http://localhost:8000/api/v1/connections/oauth/google-drive/callback`
- OneDrive: `http://localhost:8000/api/v1/connections/oauth/onedrive/callback`
- Browser return: `http://localhost:3000/connections`

Register the callback URLs exactly in each provider's OAuth application. Configure the matching client ID, client secret, and callback URI in `apps/api/.env`. Set `WEB_APP_ORIGIN` to the trusted web origin and provide a 32-byte URL-safe base64 encryption key. OAuth remains unavailable until its provider credentials are configured. Google file selection uses the same registered callback through a top-level OnePick redirect; it does not rely on a browser-embedded Picker frame or a browser-held OAuth token.

## Requested delegated scopes

- Google Drive account linking: `openid email profile https://www.googleapis.com/auth/drive.file`. File selection uses a separate OnePick request with only `drive.file`; Google grants access to the files selected in that flow. This scope does not authorize a broad listing of the user's entire Drive.
- OneDrive: `openid profile email offline_access Files.Read`. The backend must still enforce Contexo's saved selections for every browse/import/sync operation.

Account linking uses high-entropy one-time OAuth state, PKCE (S256), and a nonce. The callback consumes state once, validates the token signature, audience, issuer, and nonce, and never redirects with provider tokens or authorization codes. The separate Google OnePick request is also bound to a one-time user and connection state with PKCE; Google returns picked file IDs with the authorization code, and the API exchanges the code and verifies each selected file before saving it. API access-log middleware removes query strings after request handling so OAuth callback codes, file IDs, and state are not retained in Uvicorn access logs; configure reverse proxies and external observability to redact callback query strings too. Provider refresh tokens remain server-side and encrypted.

## Disconnect and reconnect

Disconnect stops Contexo from using the account and deletes its locally stored credentials while preserving imported Contexo content. Google token revocation is attempted best-effort; users can also remove Contexo from their Google account's third-party connections. Microsoft Graph has no equivalent per-user app-token revocation endpoint in this delegated flow; users can remove Contexo's consent from their Microsoft account's app permissions. Reconnecting the same provider account retains its saved scopes; a different account requires disconnecting first and clears old selection/checkpoint rows.

OAuth client secrets and encryption keys must remain server-side. Rotate the credential encryption key only with a planned decrypt-and-re-encrypt operation for stored credentials; changing it directly makes existing credentials unreadable.
