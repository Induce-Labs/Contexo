"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ConnectedAccountResponse,
  fetchConnectionSelections,
  fetchPickerToken,
  fetchProviderResources,
  importConnectionSelections,
  ImportResourcesResponse,
  ProviderResourceResponse,
  replaceConnectionSelections,
  startGoogleOnePick,
  SyncSelectionResponse,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type SelectedResource = {
  external_id: string;
  external_path: string | null;
  resource_type: "folder" | "file";
  name: string;
  mime_type: string | null;
};

type PickerDoc = { id: string; name?: string; mimeType?: string };
type PickerData = { action?: string; docs?: PickerDoc[] };
type PickerView = { setMode(mode: string): PickerView };
type PickerBuilder = {
  addView(view: PickerView): PickerBuilder;
  setOAuthToken(token: string): PickerBuilder;
  setDeveloperKey(key: string): PickerBuilder;
  setAppId(id: string): PickerBuilder;
  setCallback(callback: (data: PickerData) => void): PickerBuilder;
  build(): { setVisible(value: boolean): void };
};
type PickerApi = {
  ViewId: { DOCS: string };
  Action: { PICKED: string; CANCEL: string; ERROR?: string };
  DocsView: new (viewId: string) => PickerView;
  PickerBuilder: new () => PickerBuilder;
};
type PickerWindow = { gapi?: { load(api: string, options: { callback: () => void; onerror?: () => void; ontimeout?: () => void; timeout?: number }): void }; google?: { picker?: PickerApi } };

function loadPickerScript(): Promise<void> {
  return new Promise((resolve, reject) => {
    const id = "google-picker-api";
    const existing = document.getElementById(id) as HTMLScriptElement | null;
    const google = window as unknown as PickerWindow;
    if (existing?.dataset.loaded === "true" || google.gapi) return resolve();
    const script = existing || document.createElement("script");
    const cleanup = () => { window.clearTimeout(timeout); script.removeEventListener("load", onLoad); script.removeEventListener("error", onError); };
    const timeout = window.setTimeout(() => { cleanup(); reject(new Error("Google Picker took too long to load.")); }, 15000);
    const onLoad = () => { script.dataset.loaded = "true"; cleanup(); resolve(); };
    const onError = () => { cleanup(); reject(new Error("Google Picker could not load. Check browser privacy settings or use the full-page picker.")); };
    script.addEventListener("load", onLoad, { once: true });
    script.addEventListener("error", onError, { once: true });
    if (!existing) { script.id = id; script.src = "https://apis.google.com/js/api.js"; script.async = true; document.head.appendChild(script); }
  });
}

function selectionFromApi(item: SyncSelectionResponse): SelectedResource {
  return {
    external_id: item.external_id,
    external_path: item.external_path,
    resource_type: item.resource_type,
    name: item.name || item.external_path || "Selected resource",
    mime_type: item.mime_type ?? null,
  };
}

export function ResourceSelectionManager({ account, onClose }: {
  account: ConnectedAccountResponse;
  onClose: () => void;
}) {
  const [selected, setSelected] = useState<Map<string, SelectedResource>>(new Map());
  const [savedSelections, setSavedSelections] = useState<Map<string, SelectedResource>>(new Map());
  const [removedIds, setRemovedIds] = useState<Set<string>>(new Set());
  const [resources, setResources] = useState<ProviderResourceResponse[]>([]);
  const [crumbs, setCrumbs] = useState<{ id: string | null; name: string }[]>([{ id: null, name: "OneDrive" }]);
  const [pageToken, setPageToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [importing, setImporting] = useState(false);
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<ImportResourcesResponse | null>(null);
  const [savedIds, setSavedIds] = useState<string[]>([]);
  const [dirty, setDirty] = useState(false);
  const [pickerReady, setPickerReady] = useState(false);
  const [pickerLoading, setPickerLoading] = useState(false);

  const loadFolder = useCallback(async (parentId: string | null, append = false, token?: string | null) => {
    if (account.provider === "google_drive") return;
    setLoading(true);
    setMessage("");
    try {
      const accessToken = await getAccessJwt();
      const page = await fetchProviderResources(accessToken, account.id, { parentId, pageToken: token });
      setResources((current) => append ? [...current, ...page.items] : page.items);
      setPageToken(page.next_page_token);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not load provider files.");
    } finally {
      setLoading(false);
    }
  }, [account.id, account.provider]);

  const loadSelections = useCallback(async () => {
    try {
      const token = await getAccessJwt();
      const response = await fetchConnectionSelections(token, account.id);
      const entries = response.items.map(selectionFromApi);
      if (account.provider === "google_drive") {
        setSavedSelections(new Map<string, SelectedResource>(entries.map((entry) => [entry.external_id, entry] as const)));
        setSelected(new Map());
        setRemovedIds(new Set());
      } else {
        setSelected(new Map<string, SelectedResource>(entries.map((entry) => [entry.external_id, entry] as const)));
      }
      setSavedIds(response.items.map((item) => item.id));
      setDirty(false);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not load selected files.");
    }
  }, [account.id, account.provider]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadSelections();
      if (account.provider === "onedrive") void loadFolder(null);
      else setLoading(false);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [account.provider, loadFolder, loadSelections]);

  useEffect(() => {
    if (account.provider !== "google_drive") return;
    let cancelled = false;
    const initialize = async () => {
      try {
        await loadPickerScript();
        const google = window as unknown as PickerWindow;
        if (!google.gapi) throw new Error("Google Picker API did not initialize.");
        await new Promise<void>((resolve, reject) => google.gapi!.load("picker", {
          callback: resolve,
          onerror: () => reject(new Error("Google Picker API failed to load.")),
          ontimeout: () => reject(new Error("Google Picker API timed out.")),
          timeout: 15000,
        }));
        if (!cancelled && google.google?.picker?.PickerBuilder) setPickerReady(true);
      } catch (error) {
        if (!cancelled) setMessage(error instanceof Error ? error.message : "Google Picker could not load.");
      }
    };
    void initialize();
    return () => { cancelled = true; };
  }, [account.provider]);

  function toggle(resource: ProviderResourceResponse) {
    const entry: SelectedResource = {
      external_id: resource.id,
      external_path: [...crumbs.slice(1).map((crumb) => crumb.name), resource.name].join("/"),
      resource_type: resource.resource_type,
      name: resource.name,
      mime_type: resource.mime_type,
    };
    setSelected((current) => {
      const next = new Map(current);
      if (next.has(resource.id)) next.delete(resource.id);
      else next.set(resource.id, entry);
      return next;
    });
    setDirty(true);
  }

  async function openInlineGooglePicker() {
    const apiKey = process.env.NEXT_PUBLIC_GOOGLE_PICKER_API_KEY;
    const projectNumber = process.env.NEXT_PUBLIC_GOOGLE_CLOUD_PROJECT_NUMBER;
    try {
      if (!apiKey || !projectNumber) throw new Error("Google Picker credentials are missing from the web environment.");
      const pickerApi = (window as unknown as PickerWindow).google?.picker;
      if (!pickerReady || !pickerApi) throw new Error("Inline Picker is unavailable. Use the full-page picker instead.");
      setPickerLoading(true);
      setMessage("");
      const { access_token } = await fetchPickerToken(await getAccessJwt(), account.id);
      const view = new pickerApi.DocsView(pickerApi.ViewId.DOCS).setMode("list");
      const picker = new pickerApi.PickerBuilder().addView(view).setOAuthToken(access_token)
        .setDeveloperKey(apiKey).setAppId(projectNumber)
        .setCallback((data) => {
          setPickerLoading(false);
          if (data.action === pickerApi.Action.ERROR) {
            setMessage("Google's embedded picker could not continue in this browser. Use the full-page picker below.");
            return;
          }
          if (data.action !== pickerApi.Action.PICKED || !data.docs?.length) return;
          const picked = (data.docs || []).map((doc) => ({
            external_id: doc.id, external_path: doc.name || null, resource_type: "file" as const,
            name: doc.name || "Drive file", mime_type: doc.mimeType || null,
          }));
          setRemovedIds((current) => {
            const next = new Set(current);
            picked.forEach((entry) => next.delete(entry.external_id));
            return next;
          });
          const hasNewFiles = picked.some((entry) => !savedSelections.has(entry.external_id));
          setSelected((current) => {
            const next = new Map(current);
            picked.forEach((entry) => { if (!savedSelections.has(entry.external_id)) next.set(entry.external_id, entry); });
            return next;
          });
          if (hasNewFiles || picked.some((entry) => removedIds.has(entry.external_id))) setDirty(true);
        }).build();
      picker.setVisible(true);
      setPickerLoading(false);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not open inline Google Picker.");
      setPickerLoading(false);
    }
  }

  async function pickGoogleFilesFallback() {
    try {
      setLoading(true);
      setMessage("");
      const { authorization_url } = await startGoogleOnePick(await getAccessJwt(), account.id);
      window.location.assign(authorization_url);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not open Google's full-page picker.");
      setLoading(false);
    }
  }

  async function save() {
    setSaving(true);
    setMessage("");
    try {
      const token = await getAccessJwt();
      const merged = new Map<string, SelectedResource>();
      if (account.provider === "google_drive") {
        savedSelections.forEach((entry, id) => { if (!removedIds.has(id)) merged.set(id, entry); });
      }
      selected.forEach((entry, id) => merged.set(id, entry));
      const response = await replaceConnectionSelections(token, account.id, [...merged.values()].map((entry) => ({
        external_id: entry.external_id,
        external_path: entry.external_path,
        resource_type: entry.resource_type,
      })));
      setSavedIds(response.items.map((item) => item.id));
      const savedSelection = response.items.map((item) => [
        item.external_id,
        selected.get(item.external_id) || savedSelections.get(item.external_id) || selectionFromApi(item),
      ] as const);
      if (account.provider === "google_drive") {
        setSavedSelections(new Map<string, SelectedResource>(savedSelection));
        setSelected(new Map());
        setRemovedIds(new Set());
      } else {
        setSelected(new Map<string, SelectedResource>(savedSelection));
      }
      setDirty(false);
      setMessage(account.provider === "google_drive" ? "Files added to your saved sync scope." : "Your sync selection is saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save this selection.");
    } finally {
      setSaving(false);
    }
  }

  async function importSelected() {
    setImporting(true);
    setResult(null);
    setMessage("Importing selected content. Large folders are processed in batches of up to 40 files.");
    try {
      const token = await getAccessJwt();
      let cursor = 0;
      let aggregate: ImportResourcesResponse = { imported: 0, updated: 0, skipped: 0, partial: 0, failed: [], complete: false, next_cursor: null };
      do {
        const batch = await importConnectionSelections(token, account.id, savedIds, cursor);
        aggregate = {
          imported: aggregate.imported + batch.imported,
          updated: aggregate.updated + batch.updated,
          skipped: aggregate.skipped + batch.skipped,
          partial: aggregate.partial + batch.partial,
          failed: [...aggregate.failed, ...batch.failed],
          complete: batch.complete,
          next_cursor: batch.next_cursor,
        };
        setResult(aggregate);
        cursor = batch.next_cursor ?? -1;
        if (cursor >= 0) setMessage(`Imported ${aggregate.imported + aggregate.updated} files so far…`);
      } while (cursor >= 0);
      setMessage("Import finished.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not import selected content.");
    } finally {
      setImporting(false);
    }
  }

  async function openFolder(resource: ProviderResourceResponse) {
    setCrumbs((current) => [...current, { id: resource.id, name: resource.name }]);
    await loadFolder(resource.id);
  }

  async function goToCrumb(index: number) {
    const next = crumbs.slice(0, index + 1);
    setCrumbs(next);
    await loadFolder(next[next.length - 1].id);
  }

  return (
    <section className="mt-6 rounded-[24px] border border-border bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold text-foreground">Manage {account.provider === "google_drive" ? "Google Drive files" : "OneDrive selection"}</h3>
          <p className="mt-1 text-sm text-muted">Choose the content Contexo may import and keep in sync.</p>
        </div>
        <button type="button" onClick={onClose} className="rounded-full border border-border px-3 py-2 text-sm text-foreground">Close</button>
      </div>

      {account.provider === "google_drive" ? (
        <div className="mt-5 rounded-2xl border border-border p-4">
          <p className="text-sm text-muted">Choose files from Google Drive. If Brave blocks the embedded picker, use the full-page option.</p>
          <button type="button" onClick={() => void openInlineGooglePicker()} disabled={!pickerReady || pickerLoading || loading} className="mt-3 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-foreground disabled:opacity-50">
            {!pickerReady ? "Loading Picker…" : pickerLoading ? "Opening Google Drive…" : "Choose Drive files"}
          </button>
          <button type="button" onClick={() => void pickGoogleFilesFallback()} disabled={loading} className="ml-2 mt-3 rounded-full border border-border px-4 py-2 text-sm font-semibold text-foreground disabled:opacity-50">Use full-page picker (Brave)</button>
        </div>
      ) : (
        <div className="mt-5">
          <nav aria-label="OneDrive folders" className="mb-3 flex flex-wrap items-center gap-2 text-sm">
            {crumbs.map((crumb, index) => <button key={`${crumb.id || "root"}-${index}`} type="button" onClick={() => void goToCrumb(index)} className="text-muted underline-offset-2 hover:underline">{crumb.name}{index < crumbs.length - 1 ? " /" : ""}</button>)}
          </nav>
          <div className="max-h-72 overflow-auto rounded-2xl border border-border">
            {loading ? <p className="p-4 text-sm text-muted">Loading files…</p> : resources.length === 0 ? <p className="p-4 text-sm text-muted">This folder is empty.</p> : resources.map((resource) => (
              <div key={resource.id} className="flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0">
                <input aria-label={`Select ${resource.name}`} type="checkbox" checked={selected.has(resource.id) || (account.provider === "google_drive" && savedSelections.has(resource.id) && !removedIds.has(resource.id))} onChange={() => toggle(resource)} />
                {resource.resource_type === "folder" ? (
                  <button type="button" onClick={() => void openFolder(resource)} className="min-w-0 flex-1 truncate text-left text-sm font-medium text-foreground hover:underline">📁 {resource.name}</button>
                ) : <span className="min-w-0 flex-1 truncate text-sm text-foreground">{resource.name}</span>}
                <span className="hidden max-w-48 truncate text-xs text-muted sm:block">{resource.mime_type || "Folder"}</span>
              </div>
            ))}
          </div>
          {pageToken && <button type="button" onClick={() => void loadFolder(crumbs[crumbs.length - 1].id, true, pageToken)} disabled={loading} className="mt-3 text-sm font-medium text-foreground underline">Load more</button>}
        </div>
      )}

      {account.provider === "google_drive" && <div className="mt-5 rounded-2xl bg-accent-soft/40 p-4">
        <h4 className="text-sm font-semibold text-foreground">Saved sync scope ({savedSelections.size - removedIds.size})</h4>
        {savedSelections.size - removedIds.size === 0 ? <p className="mt-2 text-sm text-muted">No files saved yet.</p> : (
          <ul className="mt-2 space-y-2">
            {[...savedSelections.values()].filter((entry) => !removedIds.has(entry.external_id)).map((entry) => <li key={entry.external_id} className="flex items-center justify-between gap-3 text-sm text-foreground">
              <span className="truncate">{entry.resource_type === "folder" ? "📁 " : "📄 "}{entry.external_path || entry.name}</span>
              <button type="button" onClick={() => { setRemovedIds((current) => new Set(current).add(entry.external_id)); setDirty(true); }} className="shrink-0 text-muted underline">Remove</button>
            </li>)}
          </ul>
        )}
      </div>}

      <div className="mt-5 rounded-2xl bg-accent-soft/40 p-4">
        <h4 className="text-sm font-semibold text-foreground">{account.provider === "google_drive" ? `Selected to add (${selected.size})` : `Selected sync scope (${selected.size})`}</h4>
        {selected.size === 0 ? <p className="mt-2 text-sm text-muted">{account.provider === "google_drive" ? "No new files selected." : "No files or folders selected yet."}</p> : (
          <ul className="mt-2 space-y-2">
            {[...selected.values()].map((entry) => <li key={entry.external_id} className="flex items-center justify-between gap-3 text-sm text-foreground">
              <span className="truncate">{entry.resource_type === "folder" ? "📁 " : "📄 "}{entry.external_path || entry.name}</span>
              <button type="button" onClick={() => { setSelected((current) => { const next = new Map(current); next.delete(entry.external_id); return next; }); setDirty(true); }} className="shrink-0 text-muted underline">Remove</button>
            </li>)}
          </ul>
        )}
      </div>

      {message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}
      {result && <p className="mt-2 text-sm text-muted">Imported {result.imported}; updated {result.updated}; partial extraction {result.partial}; failed {result.failed.length}.</p>}
      {result?.failed.length ? <ul className="mt-2 list-disc pl-5 text-xs text-muted">{result.failed.slice(0, 5).map((failure) => <li key={failure.resource_id}>{failure.reason}</li>)}</ul> : null}
      <div className="mt-5 flex flex-wrap gap-2">
        <button type="button" onClick={() => void save()} disabled={saving || loading || !dirty} className="rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-50">{saving ? "Saving…" : account.provider === "google_drive" ? "Add selection" : "Save selection"}</button>
        <button type="button" onClick={() => void importSelected()} disabled={importing || savedIds.length === 0 || saving || dirty} className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-50">{importing ? "Importing…" : "Import selected"}</button>
      </div>
    </section>
  );
}
