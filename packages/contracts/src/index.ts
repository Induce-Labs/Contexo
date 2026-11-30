/**
 * Shared API contracts.
 * Keep these aligned with FastAPI response schemas; do not import backend internals.
 */

export type HealthResponse = {
  status: string;
  service: string;
  environment: string;
};

export type ApiErrorBody = {
  code: string;
  message: string;
  details?: Record<string, unknown>;
};

export type ApiErrorResponse = {
  error: ApiErrorBody;
};

export type MeResponse = {
  user_id: string;
  email: string | null;
  name: string | null;
};

export {
  CATEGORY_IDS,
  CONTENT_TYPES,
  CATEGORY_BY_CONTENT_TYPE,
  LINK_SOURCE_SECTIONS,
  LINK_SOURCE_SECTION_LABELS,
  LINK_SOURCE_FOLDERS,
  isCategoryId,
  isContentType,
  isLinkSourceSection,
  type CategoryId,
  type ContentType,
  type LinkSourceSection,
} from "./taxonomy";
