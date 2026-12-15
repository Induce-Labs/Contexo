"use client";

import { useEffect, useRef } from "react";

/** Event the Imports panel sends when an import job finishes, so lists can show new items right away. */
export const IMPORT_FINISHED_EVENT = "contexo-import-finished";

/** Run `onFinished` whenever an import job completes (the latest callback is always used). */
export function useImportFinished(onFinished: () => void): void {
  const callback = useRef(onFinished);
  useEffect(() => { callback.current = onFinished; });
  useEffect(() => {
    const handler = () => callback.current();
    window.addEventListener(IMPORT_FINISHED_EVENT, handler);
    return () => window.removeEventListener(IMPORT_FINISHED_EVENT, handler);
  }, []);
}
