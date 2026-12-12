# OneDrive with Nango

The Connections page supports browsing and importing files and folders from a user-scoped Nango OneDrive connection. Folder selection includes accessible nested files; imports are manual snapshots into Collection storage. Each request is limited to 50 files, 100 folders and 25 MiB per file. Unsupported formats are reported individually and previously imported file IDs are skipped.

The development configuration defaults to the Nango `one-drive-personal` integration and the personal OneDrive API. For a OneDrive for Business integration, set `NANGO_ONEDRIVE_INTEGRATION_ID` to its configured Nango integration ID and `NANGO_ONEDRIVE_ACCOUNT_TYPE=business`; use `personal` for OneDrive Personal. The Nango integration must grant permission to read the user's files. Users authorize their own Microsoft account through Nango Connect.

Downloads are requested through Nango's proxy. If Microsoft returns a preauthenticated download redirect, the API validates its host and downloads it without forwarding the Nango authorization header. Download URLs and provider credentials are not sent to the browser.
