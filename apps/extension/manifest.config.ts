import { defineManifest } from "@crxjs/vite-plugin";

export default function createManifest(webAppOrigin: string, name: string) {
  return defineManifest({
    manifest_version: 3,
    name,
    description: "Save webpages and selected text to your Contexo space",
    version: "0.1.0",
    icons: {
      "16": "icons/icon-16.png",
      "32": "icons/icon-32.png",
      "48": "icons/icon-48.png",
      "128": "icons/icon-128.png",
    },
    action: {
      default_popup: "src/popup/index.html",
      default_title: "Save to Contexo",
      default_icon: {
        "16": "icons/icon-16.png",
        "32": "icons/icon-32.png",
        "48": "icons/icon-48.png",
        "128": "icons/icon-128.png",
      },
    },
    background: {
      service_worker: "src/background/service-worker.ts",
      type: "module",
    },
    content_scripts: [
      {
        matches: ["http://*/*", "https://*/*"],
        js: ["src/content/main.iife.ts"],
        run_at: "document_idle",
      },
    ],
    permissions: ["activeTab", "contextMenus", "scripting", "storage", "tabs"],
    host_permissions: [
      "http://localhost:8000/*",
      "http://localhost:3000/*",
      "http://*/*",
      "https://*/*",
    ],
    externally_connectable: {
      matches: [`${webAppOrigin}/*`],
    },
  });
}
