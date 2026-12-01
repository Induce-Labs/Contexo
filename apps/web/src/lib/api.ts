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

  const response = await fetch(url, {
    method: opts?.method ?? "GET",
    headers,
    cache: "no-store",
    body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });

  if (!response.ok) {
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
};

export type FolderResponse = {
  id: string;
  category_id: string;
  parent_folder_id: string | null;
  name: string;
  item_count?: number;
  created_at: string;
  updated_at: string;
};

export type SourceSectionResponse = {
  id: string;
  name: string;
  item_count: number;
};

export function fetchHealth(): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health");
}

export function fetchMe(accessToken: string): Promise<MeResponse> {
  return apiGet<MeResponse>("/me", { accessToken });
}

export function fetchCategoryItems(
  accessToken: string,
  categoryId: string,
  sourceSection?: string,
): Promise<{ items: ItemResponse[] }> {
  const params = new URLSearchParams({ category_id: categoryId, limit: "100" });
  if (sourceSection) {
    params.set("source_section", sourceSection);
  }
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
): Promise<{ items: ItemResponse[] }> {
  return apiGet<{ items: ItemResponse[] }>(`/folders/${folderId}/items`, { accessToken });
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
