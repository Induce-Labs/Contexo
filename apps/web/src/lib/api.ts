/**
 * Thin client for the Contexo FastAPI backend.
 * Browser calls should attach a Neon Auth JWT from authClient.getSession().
 */

const DEFAULT_API_BASE_URL = "http://localhost:8000/api/v1";

export function getApiBaseUrl(): string {
  const value = process.env.NEXT_PUBLIC_API_BASE_URL;
  if (!value) {
    return DEFAULT_API_BASE_URL;
  }
  return value.replace(/\/$/, "");
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    message: string,
    opts: { status: number; code: string; details?: Record<string, unknown> },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = opts.status;
    this.code = opts.code;
    this.details = opts.details ?? {};
  }
}

type ErrorPayload = {
  error?: {
    code?: string;
    message?: string;
    details?: Record<string, unknown>;
  };
};

async function apiRequest<T>(
  path: string,
  opts?: {
    accessToken?: string;
    method?: string;
    body?: unknown;
  },
): Promise<T> {
  const url = `${getApiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
  const headers: HeadersInit = { Accept: "application/json" };
  if (opts?.accessToken) {
    headers.Authorization = `Bearer ${opts.accessToken}`;
  }
  if (opts?.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const method = opts?.method ?? "GET";
  let response: Response | undefined;
  for (let attempt = 0; attempt < (method === "GET" ? 3 : 1); attempt++) {
    try {
      response = await fetch(url, {
        method, headers, cache: "no-store",
        body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
      });
      if (![502, 503, 504].includes(response.status) || method !== "GET") break;
    } catch (error) {
      if (method !== "GET" || attempt === 2) throw error;
      response = undefined;
    }
    if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 300 * (attempt + 1)));
  }
  if (!response) throw new Error("Could not reach Contexo. Check your connection and retry.");

  if (!response.ok) {
    // Lets the cached access token be dropped (see lib/auth/access-token.ts) without importing client code here.
    if (response.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event("contexo-auth-rejected"));
    let payload: ErrorPayload = {};
    try {
      payload = (await response.json()) as ErrorPayload;
    } catch {
      throw new ApiError(`API request failed with status ${response.status}`, {
        status: response.status,
        code: "http_error",
      });
    }

    throw new ApiError(payload.error?.message ?? "API request failed", {
      status: response.status,
      code: payload.error?.code ?? "http_error",
      details: payload.error?.details,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function apiGet<T>(
  path: string,
  opts?: { accessToken?: string },
): Promise<T> {
  return apiRequest<T>(path, opts);
}

export async function apiPost<T>(
  path: string,
  body: unknown,
  opts?: { accessToken?: string },
): Promise<T> {
  return apiRequest<T>(path, { ...opts, method: "POST", body });
}

export async function apiPatch<T>(
  path: string,
  body: unknown,
  opts?: { accessToken?: string },
): Promise<T> {
  return apiRequest<T>(path, { ...opts, method: "PATCH", body });
}

export async function apiDelete(path: string, opts?: { accessToken?: string }): Promise<void> {
  await apiRequest<void>(path, { ...opts, method: "DELETE" });
}

export async function fetchItemImagePreview(accessToken: string, itemId: string): Promise<Blob> {
  const response = await fetch(`${getApiBaseUrl()}/items/${encodeURIComponent(itemId)}/image-preview`, {
    headers: { Authorization: `Bearer ${accessToken}`, Accept: "image/*" },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`Could not load image preview (HTTP ${response.status}).`);
  }
  return response.blob();
}

export type HealthResponse = {
  status: string;
  service: string;
  environment: string;
};

export type MeResponse = {
  user_id: string;
  email: string | null;
  name: string | null;
};

export type ItemResponse = {
  id: string;
  category_id: string;
  content_type: string;
  title: string | null;
  source_url: string | null;
  source_domain: string | null;
  source_section: string | null;
  extracted_text?: string | null;
  created_at: string;
  updated_at: string;
  mime_type?: string | null;
  byte_size?: number | null;
  /** A Notion page that lives inside another imported page. */
  notion_subpage?: boolean;
};

export type ItemText = { text: string; truncated: boolean };
export type ItemDetail = {
  item: ItemResponse;
  has_file: boolean;
  preview_url: string | null;
  spaces: { id: string; name: string }[];
  saved_text: ItemText | null;
  documents: (ItemText & { space_names: string[] })[];
};
export function fetchItemDetail(accessToken: string, itemId: string): Promise<ItemDetail> { return apiGet(`/items/${encodeURIComponent(itemId)}/detail`, { accessToken }); }
export function fetchUploadFormats(accessToken: string): Promise<{ items: { id: string; count: number }[] }> { return apiGet("/upload-formats", { accessToken }); }
export function fetchUploadFormatItems(accessToken: string, group: string, limit = 50, offset = 0): Promise<{ items: ItemResponse[] }> { const params = new URLSearchParams({ limit: String(limit), offset: String(offset) }); return apiGet(`/upload-formats/${encodeURIComponent(group)}/items?${params}`, { accessToken }); }
export function fetchUploadedFileUrl(accessToken: string, itemId: string): Promise<{ url: string }> { return apiGet(`/items/${encodeURIComponent(itemId)}/file-url`, { accessToken }); }
export async function uploadFile(accessToken: string, file: File, group?: string): Promise<void> {
  const params = new URLSearchParams({ filename: file.name });
  params.set("scope", group === "images" ? "images" : "files");
  if (group) params.set("group", group);
  const response = await fetch(`${getApiBaseUrl()}/uploads?${params}`, { method: "POST", headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/octet-stream" }, body: file });
  if (!response.ok) { const payload = await response.json().catch(() => null); throw new Error(payload?.error?.message || `Upload failed (HTTP ${response.status}).`); }
}

export type RecentItemResponse = ItemResponse & { activity_at: string };

export type FolderResponse = {
  id: string;
  category_id: string;
  parent_folder_id: string | null;
  name: string;
  item_count?: number;
  created_at: string;
  updated_at: string;
};

export type SpaceResponse = { id: string; name: string; description: string | null; item_count: number; created_at: string; updated_at: string };
type SpaceList = { items: SpaceResponse[] };
const SPACE_LIST_CACHE_MS = 20_000;
let spaceListCache: { accessToken: string; response: Promise<SpaceList>; expiresAt: number } | undefined;

export function clearSpaceListCache(): void {
  spaceListCache = undefined;
}

export function fetchSpaces(accessToken: string, { reuse = false } = {}): Promise<SpaceList> {
  if (typeof window === "undefined") return apiGet("/spaces", { accessToken });
  if (reuse && spaceListCache?.accessToken === accessToken && Date.now() < spaceListCache.expiresAt) {
    return spaceListCache.response;
  }
  const response = apiGet<SpaceList>("/spaces", { accessToken });
  const entry = { accessToken, response, expiresAt: Date.now() + SPACE_LIST_CACHE_MS };
  spaceListCache = entry;
  void response.catch(() => {
    if (spaceListCache === entry) clearSpaceListCache();
  });
  return response;
}

export async function createSpace(accessToken: string, payload: { name: string; description?: string }): Promise<SpaceResponse> {
  const space = await apiPost<SpaceResponse>("/spaces", payload, { accessToken });
  clearSpaceListCache();
  return space;
}
export function fetchSpace(accessToken: string, spaceId: string): Promise<SpaceResponse> { return apiGet(`/spaces/${spaceId}`, { accessToken }); }
export async function updateSpace(accessToken: string, spaceId: string, payload: { name?: string; description?: string | null }): Promise<SpaceResponse> {
  const space = await apiPatch<SpaceResponse>(`/spaces/${spaceId}`, payload, { accessToken });
  clearSpaceListCache();
  return space;
}
export async function deleteSpace(accessToken: string, spaceId: string): Promise<void> {
  await apiDelete(`/spaces/${spaceId}`, { accessToken });
  clearSpaceListCache();
}
export function fetchSpaceItems(accessToken: string, spaceId: string, opts: { q?: string; sort?: string; content_type?: string; source_section?: string; offset?: string } = {}): Promise<{ items: ItemResponse[] }> {
  const params = new URLSearchParams({ limit: "100" });
  for (const [key, value] of Object.entries(opts)) if (value) params.set(key, value);
  return apiGet(`/spaces/${spaceId}/items?${params}`, { accessToken });
}
export function addItemsToSpace(accessToken: string, spaceId: string, itemIds: string[]): Promise<void> { return apiPost(`/spaces/${spaceId}/items`, { item_ids: itemIds }, { accessToken }); }
export function removeItemFromSpace(accessToken: string, spaceId: string, itemId: string): Promise<void> { return apiDelete(`/spaces/${spaceId}/items/${itemId}`, { accessToken }); }
export type SpaceExtraction = { item_id:string; title:string|null; extraction_id:string|null; extraction_type:string|null; status:string; stage:string; posts_total:number; posts_completed:number; reels_total:number; reels_completed:number; pages_total:number; pages_completed:number; message:string|null; last_error:string|null; updated_at:string; has_extracted_content?:boolean; indexing_status?:string|null; indexing_stage?:string|null; indexing_error?:string|null };
export function fetchSpaceExtractions(accessToken:string,spaceId:string):Promise<{items:SpaceExtraction[]}>{return apiGet(`/spaces/${spaceId}/extractions`,{accessToken});}
export type SpaceExtractionContent = { text: string | null; source_url: string | null; provenance_status: string | null; provenance_warning: string | null };
export function fetchSpaceExtractionContent(accessToken: string, spaceId: string, itemId: string): Promise<SpaceExtractionContent> {
  return apiGet(`/spaces/${spaceId}/items/${itemId}/extraction/content`, { accessToken });
}
export async function streamSpaceExtractions(
  accessToken: string,
  spaceId: string,
  signal: AbortSignal,
  onItems: (items: SpaceExtraction[]) => void,
): Promise<void> {
  const response = await fetch(`${getApiBaseUrl()}/spaces/${spaceId}/extractions/events`, {
    headers: { Accept: "text/event-stream", Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    if (response.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event("contexo-auth-rejected"));
    const payload = await response.json().catch(() => ({})) as ErrorPayload;
    throw new ApiError(payload.error?.message ?? `Could not open Collection updates (${response.status}).`, {
      status: response.status,
      code: payload.error?.code ?? "http_error",
      details: payload.error?.details,
    });
  }
  if (!response.body) throw new Error("The server did not open a Collection update stream.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split(/\r?\n\r?\n/);
      buffer = events.pop() ?? "";
      for (const event of events) {
        const data = event.split(/\r?\n/).filter(line => line.startsWith("data:")).map(line => line.slice(5).trim()).join("\n");
        if (!data) continue;
        const payload = JSON.parse(data) as { items?: SpaceExtraction[] };
        if (Array.isArray(payload.items)) onItems(payload.items);
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
  }
}
export function refreshSpaceExtraction(accessToken:string,spaceId:string,itemId:string):Promise<{status:string}>{return apiPost(`/spaces/${spaceId}/items/${itemId}/extraction/refresh`,{}, {accessToken});}
export function retrySpaceIndexing(accessToken:string,spaceId:string,itemId:string):Promise<{status:string}>{return apiPost(`/spaces/${spaceId}/items/${itemId}/indexing/retry`,{}, {accessToken});}

export type SourceSectionResponse = {
  id: string;
  name: string;
  item_count: number;
};

export type ConnectedAccountResponse = {
  id: string;
  provider: string;
  provider_account_id: string | null;
  status: "connected" | "disconnected" | "error";
  display_name: string | null;
  connected_at: string;
  updated_at: string;
  disconnected_at: string | null;
  last_successful_sync_at: string | null;
};

export type SyncSelectionResponse = {
  id: string;
  connected_account_id: string;
  external_id: string;
  external_path: string | null;
  resource_type: "folder" | "file";
  created_at: string;
  name?: string | null;
  mime_type?: string | null;
};

export type ImportResourcesResponse = {
  imported: number;
  updated: number;
  skipped: number;
  partial: number;
  failed: { resource_id: string; reason: string }[];
  complete: boolean;
  next_cursor: number | null;
};

export function fetchConnections(accessToken: string): Promise<{ items: ConnectedAccountResponse[] }> {
  return apiGet("/connections", { accessToken });
}

export function startProviderOAuth(accessToken: string, provider: string): Promise<{ authorization_url: string }> {
  return apiPost(`/connections/oauth/${provider === "google_drive" ? "google-drive" : provider}/start`, {}, { accessToken });
}

export function disconnectProvider(accessToken: string, connectionId: string): Promise<ConnectedAccountResponse> {
  return apiPost(`/connections/${connectionId}/disconnect`, {}, { accessToken });
}

export function fetchConnectionSelections(accessToken: string, connectionId: string): Promise<{ items: SyncSelectionResponse[] }> {
  return apiGet(`/connections/${connectionId}/selections`, { accessToken });
}

export function replaceConnectionSelections(
  accessToken: string,
  connectionId: string,
  items: { external_id: string; external_path?: string | null; resource_type: "folder" | "file" }[],
): Promise<{ items: SyncSelectionResponse[] }> {
  return apiRequest(`/connections/${connectionId}/selections`, {
    accessToken, method: "PUT", body: { items },
  });
}

export function importConnectionSelections(
  accessToken: string,
  connectionId: string,
  selectionIds: string[],
  cursor = 0,
): Promise<ImportResourcesResponse> {
  return apiPost(`/connections/${connectionId}/import`, { selection_ids: selectionIds, cursor }, { accessToken });
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health");
}

export function fetchRecents(
  accessToken: string,
  limit = 50,
  offset = 0,
): Promise<{ items: RecentItemResponse[] }> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return apiGet(`/recents?${params.toString()}`, { accessToken });
}

export function fetchMe(accessToken: string): Promise<MeResponse> {
  return apiGet<MeResponse>("/me", { accessToken });
}

export function fetchCategoryItems(
  accessToken: string,
  categoryId: string,
  sourceSection?: string,
  limit = 50,
  offset = 0,
): Promise<{ items: ItemResponse[] }> {
  const params = new URLSearchParams({ category_id: categoryId, limit: String(limit), offset: String(offset) });
  if (sourceSection) params.set("source_section", sourceSection);
  return apiGet<{ items: ItemResponse[] }>(`/items?${params.toString()}`, { accessToken });
}

export function fetchLinkSourceSections(
  accessToken: string,
): Promise<{ category_id: string; items: SourceSectionResponse[] }> {
  return apiGet("/categories/links/source-sections", { accessToken });
}

export function fetchCategoryFolders(
  accessToken: string,
  categoryId: string,
): Promise<{ items: FolderResponse[] }> {
  const params = new URLSearchParams({ category_id: categoryId, limit: "100" });
  return apiGet<{ items: FolderResponse[] }>(`/folders?${params.toString()}`, { accessToken });
}

export function fetchFolder(
  accessToken: string,
  folderId: string,
): Promise<FolderResponse> {
  return apiGet<FolderResponse>(`/folders/${folderId}`, { accessToken });
}

export function fetchFolderItems(
  accessToken: string,
  folderId: string,
  limit = 50,
  offset = 0,
): Promise<{ items: ItemResponse[] }> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return apiGet<{ items: ItemResponse[] }>(`/folders/${folderId}/items?${params}`, { accessToken });
}

export function createFolder(
  accessToken: string,
  payload: { category_id: string; name: string; parent_folder_id?: string | null },
): Promise<FolderResponse> {
  return apiPost<FolderResponse>("/folders", payload, { accessToken });
}

export function addItemToFolder(
  accessToken: string,
  folderId: string,
  itemId: string,
): Promise<void> {
  return apiPost<void>(`/folders/${folderId}/items`, { item_id: itemId }, { accessToken });
}

export function moveItemToFolder(
  accessToken: string,
  folderId: string,
  payload: { item_id: string; from_folder_id?: string | null },
): Promise<void> {
  return apiPost<void>(`/folders/${folderId}/move-item`, payload, { accessToken });
}

export function deleteSavedItem(accessToken: string, itemId: string): Promise<void> {
  return apiDelete(`/items/${itemId}`, { accessToken });
}

export function searchSavedItems(
  accessToken: string,
  query: string,
): Promise<{ query: string; items: ItemResponse[] }> {
  const params = new URLSearchParams({ q: query });
  return apiGet<{ query: string; items: ItemResponse[] }>(`/search?${params.toString()}`, {
    accessToken,
  });
}

export function renameSavedItem(
  accessToken: string,
  itemId: string,
  title: string,
): Promise<ItemResponse> {
  return apiPatch<ItemResponse>(`/items/${itemId}`, { title }, { accessToken });
}

export function deleteFolder(accessToken: string, folderId: string): Promise<void> {
  return apiDelete(`/folders/${folderId}`, { accessToken });
}

export function uploadIntoFolder(
  accessToken: string,
  folderId: string,
  payload: { filename?: string; mime_type?: string; title?: string },
): Promise<ItemResponse> {
  return apiPost<ItemResponse>(`/folders/${folderId}/uploads`, payload, { accessToken });
}

export function startGoogleOnePick(accessToken: string, connectionId: string): Promise<{ authorization_url: string }> {
  return apiPost(`/connections/${connectionId}/google-onepick/start`, {}, { accessToken });
}

export function fetchPickerToken(accessToken: string, connectionId: string): Promise<{ access_token: string }> {
  return apiPost(`/connections/${connectionId}/picker-token`, {}, { accessToken });
}

/** Deletes an imported folder and the items saved in it; the Drive/Notion source is untouched. */
export function deleteImportedFolder(accessToken: string, folderId: string): Promise<void> {
  return apiDelete(`/connections/imported-folders/${encodeURIComponent(folderId)}`, { accessToken });
}

export type SpaceFolder = { id: string; name: string; provider: string; item_count: number; added_at: string };
export function fetchSpaceFolders(accessToken: string, spaceId: string): Promise<{ items: SpaceFolder[] }> {
  return apiGet(`/spaces/${spaceId}/folders`, { accessToken });
}
export function addFolderToSpace(accessToken: string, spaceId: string, folderId: string): Promise<void> {
  return apiPost(`/spaces/${spaceId}/folders`, { folder_id: folderId }, { accessToken });
}
export function removeFolderFromSpace(accessToken: string, spaceId: string, folderId: string): Promise<void> {
  return apiDelete(`/spaces/${spaceId}/folders/${folderId}`, { accessToken });
}

/** Sync: new/updated files and pages found in imported Drive folders and Notion pages/databases. */
export type SyncUpdateGroup = { provider: "notion" | "google_drive"; target: "folder" | "page"; id: string; name: string; new_count: number; updated_count: number };
export type SyncSuggestion = { id: string; provider: "notion" | "google_drive"; change: "new" | "updated"; title: string; kind: "page" | "file" };
export function fetchSyncUpdates(accessToken: string): Promise<{ items: SyncUpdateGroup[]; total: number }> {
  return apiGet("/sync/updates", { accessToken });
}
export function checkSync(accessToken: string, scope: { folder_id?: string; item_id?: string } = {}): Promise<{ checked: boolean }> {
  return apiPost("/sync/check", scope, { accessToken });
}
export function fetchSyncSuggestions(accessToken: string, scope: { folder_id?: string; item_id?: string }): Promise<{ pending: SyncSuggestion[]; in_contexo: string[] }> {
  return apiGet(`/sync/suggestions?${new URLSearchParams(scope as Record<string, string>)}`, { accessToken });
}
export function applySyncSuggestions(accessToken: string, body: { import_ids: string[]; ignore_ids: string[] }): Promise<{ queued: number; ignored: number }> {
  return apiPost("/sync/apply", body, { accessToken });
}
/** Href of the folder or Notion page an update group belongs to. */
export function syncTargetHref(group: Pick<SyncUpdateGroup, "target" | "id">): string {
  return group.target === "folder" ? `/categories/imported-folders/${group.id}?updates=1` : `/notion/${group.id}?updates=1`;
}
export type BrainNode = { id: string; item_id: string; type: "item" | "concept"; label: string; content_type: string; source_domain: string | null; source_section: string | null; processing_status: string; created_at: string };
export type BrainEdge = { id: string; source: string; target: string; type: string; confidence: number };
export type BrainGraph = { space: { id: string; name: string }; nodes: BrainNode[]; edges: BrainEdge[]; metadata: { item_count: number; concept_count: number; next_offset: number | null } };
export type BrainDetails = BrainNode & { source_url: string | null; description: string | null; has_file: boolean; related_concepts: BrainNode[]; connected_items: BrainNode[] };
export function fetchBrain(token: string, spaceId: string, offset = 0, contentType = "") {
  const params = new URLSearchParams({ offset: String(offset) });
  if (contentType) params.set("content_type", contentType);
  return apiGet<BrainGraph>(`/spaces/${spaceId}/brain?${params}`, { accessToken: token });
}
export function searchBrain(token: string, spaceId: string, query: string, contentType = "") {
  const params = new URLSearchParams({ q: query });
  if (contentType) params.set("content_type", contentType);
  return apiGet<BrainGraph>(`/spaces/${spaceId}/brain/search?${params}`, { accessToken: token });
}
export function fetchBrainNode(token: string, spaceId: string, nodeId: string) {
  return apiGet<BrainDetails>(`/spaces/${spaceId}/brain/nodes/${encodeURIComponent(nodeId)}`, { accessToken: token });
}

export type UnifiedNode = { id: string; type: "space" | "item" | "concept" | "entity" | "topic"; label: string; space_ids?: string[]; space_id?: string; item_id?: string; content_type?: string; source_domain?: string | null; added_at?: string; item_count?: number; unfiled?: boolean; cursor?: string | null; match_count?: number };
export type UnifiedEdge = { id: string; source: string; target: string; type: "in_space" | "mentions"; space_ids?: string[]; confidence?: number };
export type UnifiedGraph = { nodes: UnifiedNode[]; edges: UnifiedEdge[]; cursor: string | null; truncated: boolean; counts: { spaces: number; items: number; unfiled: number; concepts: number; entities: number; topics: number } };
export type UnifiedDetails = UnifiedNode & { spaces: { id: string; name: string }[]; connected: UnifiedNode[]; possibly_same: UnifiedNode[]; selections?: UnifiedSelection[]; source_url?: string | null; description?: string | null; has_file?: boolean };
export type UnifiedSelection = { spaces: { id: string; name: string }[]; text: string | null; source_url: string | null; provenance_status: string | null };
export type UnifiedEvidence = { evidence: { result_id: string; spaces: { id: string; name: string }[]; verified: boolean; quotes: { text: string }[]; provenance_status: string; source_url: string | null }[] };

function brainQuery(params: Record<string, string | null | undefined>) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  return query.size ? `?${query}` : "";
}
export function fetchUnifiedBrain(token: string, params: { content_type?: string; kind?: string; space_id?: string; cursor?: string | null; limit?: string } = {}) {
  return apiGet<UnifiedGraph>(`/brain/overview${brainQuery(params)}`, { accessToken: token });
}
export function fetchUnfiledBrain(token: string, params: { content_type?: string; cursor?: string | null } = {}) {
  return apiGet<UnifiedGraph>(`/brain/unfiled${brainQuery(params)}`, { accessToken: token });
}
export function searchUnifiedBrain(token: string, params: { q: string; content_type?: string; kind?: string }) {
  return apiGet<UnifiedGraph>(`/brain/search${brainQuery(params)}`, { accessToken: token });
}
export function fetchUnifiedNode(token: string, nodeId: string) {
  return apiGet<UnifiedDetails>(`/brain/nodes/${encodeURIComponent(nodeId)}`, { accessToken: token });
}
export function fetchUnifiedNeighbors(token: string, nodeId: string) {
  return apiGet<UnifiedGraph>(`/brain/nodes/${encodeURIComponent(nodeId)}/neighbors`, { accessToken: token });
}
export function fetchUnifiedEvidence(token: string, itemId: string, nodeId: string) {
  return apiGet<UnifiedEvidence>(`/brain/evidence/${itemId}/${encodeURIComponent(nodeId)}`, { accessToken: token });
}

export type BrainConsent = {
  granted: boolean; policy_version: string; needs_renewal: boolean; consented_at: string | null;
  processing_enabled: boolean; eligible: boolean; provider: string; model: string | null; zero_retention_required: boolean;
  items: { waiting: number; processing: number; done: number; skipped: number; stopped: number };
  reasons: Record<string, number>;
};
export function fetchBrainConsent(token: string) {
  return apiGet<BrainConsent>("/brain/consent", { accessToken: token });
}
export function updateBrainConsent(token: string, granted: boolean, policyVersion: string) {
  return apiRequest<BrainConsent>("/brain/consent", { accessToken: token, method: "PUT", body: { granted, policy_version: policyVersion } });
}
