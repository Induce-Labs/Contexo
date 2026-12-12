# Provider connections

Google Drive, OneDrive Personal and Notion use provider-owned OAuth applications. The API holds access and refresh tokens in encrypted storage and uses user-bound, one-time OAuth state. Users must reconnect after the connection-provider migration; previously imported content is retained.

The Connections page supports manual imports. Google Picker uses `drive.file`; selecting a folder may not grant access to all descendants. Google Docs, Sheets and Slides are exported to Office formats. OneDrive imports are limited to personal accounts. Notion imports pages, child pages and database content shared during authorization. File imports currently have per-request and file-size limits.

Disconnect retains imported content, pauses registered sync roots, deletes local credentials, and attempts Google or Notion token revocation. Microsoft users can also remove the app's consent in their Microsoft account.

Automatic folder sync is not yet available. Change readers, webhook receivers and a queue foundation exist, but provider reconciliation, a deployed worker, subscription lifecycle, polling and the recovery UI still require implementation and live verification. See [migration setup](../../MIGRATION.md).
