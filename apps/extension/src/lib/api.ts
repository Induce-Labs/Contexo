import { getApiBaseUrl } from "./config";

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
  created_at: string;
  updated_at: string;
};

type ErrorPayload = {
  error?: {
    code?: string;
    message?: string;
    details?: Record<string, unknown>;
  };
  detail?: Array<{ loc?: unknown[]; msg?: string }> | string;
};

function errorMessage(payload: ErrorPayload, status: number): string {
  if (payload.error?.message) {
    return payload.error.message;
  }
  if (Array.isArray(payload.detail)) {
    const parts = payload.detail
      .map((item) => (typeof item.msg === "string" ? item.msg : ""))
      .filter((part) => part.length > 0);
    if (parts.length > 0) {
      return parts.join("; ");
    }
  }
  if (typeof payload.detail === "string" && payload.detail.trim()) {
    return payload.detail;
  }
  return `Request failed with status ${status}`;
}

async function parseError(response: Response): Promise<Error> {
  try {
    const payload = (await response.json()) as ErrorPayload;
    const message = errorMessage(payload, response.status);
    const error = new Error(message) as Error & { code?: string; status?: number };
    error.code = payload.error?.code;
    error.status = response.status;
    return error;
  } catch {
    return new Error(`Request failed with status ${response.status}`);
  }
}

export async function checkApiHealth(): Promise<HealthResponse> {
  const response = await fetch(`${getApiBaseUrl()}/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as HealthResponse;
}

export async function fetchMe(accessToken: string, signal?: AbortSignal): Promise<MeResponse> {
  const response = await fetch(`${getApiBaseUrl()}/me`, {
    method: "GET",
    signal,
    headers: {
      Accept: "application/json",
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as MeResponse;
}

export async function createSavedItem(
  accessToken: string,
  payload: {
    title?: string | null;
    source_url?: string | null;
    extracted_text?: string | null;
    indexed_text?: string | null;
    mime_type?: string | null;
    content_type_hint?: string | null;
    has_selected_text?: boolean;
  },
): Promise<ItemResponse> {
  const response = await fetch(`${getApiBaseUrl()}/items`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      Authorization: `Bearer ${accessToken}`,
    },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as ItemResponse;
}
