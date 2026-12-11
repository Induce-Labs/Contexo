# Phase 2 lifecycle defaults

These defaults were selected for the Google Drive and OneDrive initial release so implementation can proceed safely:

- Users can edit selections after setup. Removing a file or folder from the selection stops future sync for that scope; content already imported remains in Contexo and is marked as no longer actively synced.
- Provider folder structure is a sync scope and source-path hint only. Contexo does not create a matching folder tree automatically.
- Removing a synced item from Contexo deletes only the Contexo copy and stops future sync for that file; it never deletes the source file in Drive or OneDrive. If the file is under a selected folder, a per-file suppression record keeps that one item from being reimported; explicitly selecting that individual file again clears the suppression.
- If provider access is revoked outside Contexo, stop sync and mark the account as needing attention. Keep existing imported content searchable as the last successfully imported copy until the user deletes it or disconnects.
- Disconnect stops future sync, attempts Google revocation when possible, clears local provider credentials, and retains already-imported Contexo content. Microsoft users can revoke consent from their Microsoft account's app permissions.
- One provider account per user is supported. Reconnect the same account to retain selections; replacing a disconnected account clears that account's old selection/checkpoint rows while keeping imported content.
