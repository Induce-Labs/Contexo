/** Providers enabled for the Phase 2 initial release. */

export type ConnectionProvider = {
  id: string;
  name: string;
  status: "not_connected" | "connected" | "error";
};

export const CONNECTION_PROVIDERS: ConnectionProvider[] = [
  { id: "google_drive", name: "Google Drive", status: "not_connected" },
  { id: "onedrive", name: "OneDrive", status: "not_connected" },
];
