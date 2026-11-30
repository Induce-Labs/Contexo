import { defineManifest } from "@crxjs/vite-plugin";

export default defineManifest({
  manifest_version: 3,
  name: "Contexo",
  description: "Save webpages and selected text to your Contexo space",
  version: "0.1.0",
  action: {
    default_popup: "src/popup/index.html",
    default_title: "Save to Contexo",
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
    matches: ["http://localhost:3000/*", "https://contexo-seven.vercel.app/*"],
  },
});
