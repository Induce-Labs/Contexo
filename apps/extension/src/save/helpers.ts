/** Shared helpers for category save modules. */

type ApiError = Error & { code?: string };

export function isConflictError(error: unknown): boolean {
  return error instanceof Error && (error as ApiError).code === "conflict";
}

/** Duplicates are a successful save from the user's point of view. */
export function alreadySavedMessage(error: unknown): string | null {
  if (!isConflictError(error)) {
    return null;
  }
  return error instanceof Error && error.message
    ? error.message
    : "Already saved in Contexo";
}

export function shortTitleFromText(text: string): string {
  const trimmed = text.trim();
  if (trimmed.length <= 80) {
    return trimmed;
  }
  return `${trimmed.slice(0, 77)}...`;
}

export function titleFromImageUrl(srcUrl: string, pageTitle?: string): string {
  try {
    const pathname = new URL(srcUrl).pathname;
    const segment = pathname.split("/").filter(Boolean).pop();
    if (segment) {
      const decoded = decodeURIComponent(segment);
      if (decoded.length <= 120) {
        return decoded;
      }
      return `${decoded.slice(0, 117)}...`;
    }
  } catch {
    // Fall through.
  }
  const trimmedPage = pageTitle?.trim();
  if (trimmedPage) {
    return trimmedPage.length <= 80 ? trimmedPage : `${trimmedPage.slice(0, 77)}...`;
  }
  return "Image";
}

export type WithFreshToken = <T>(run: (token: string) => Promise<T>) => Promise<T>;
