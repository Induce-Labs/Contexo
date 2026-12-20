import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { crx } from "@crxjs/vite-plugin";

import createManifest from "./manifest.config";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  const hostedDevelopment = mode === "hosted-development";
  const hostedProduction = mode === "hosted-production";
  const webOrigin = new URL(hostedProduction ? "https://contexo-seven.vercel.app" : hostedDevelopment
    ? "https://contexo-git-development-aiavatar082-5700.vercel.app"
    : env.VITE_WEB_APP_ORIGIN || "http://localhost:3000").origin;
  const apiBaseUrl = hostedDevelopment || hostedProduction
    ? "https://api-development-6311b4bd.up.railway.app/api/v1"
    : env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";
  const name = hostedDevelopment ? "Contexo Development" : "Contexo";
  const manifest = createManifest(webOrigin, name);
  return {
    plugins: [react(), crx({ manifest })],
    define: {
      "import.meta.env.VITE_WEB_APP_ORIGIN": JSON.stringify(webOrigin),
      "import.meta.env.VITE_API_BASE_URL": JSON.stringify(apiBaseUrl),
    },
    server: {
      cors: {
        origin: [/chrome-extension:\/\//],
      },
    },
    build: {
      outDir: hostedProduction ? "build/production" : hostedDevelopment ? "build/development" : "dist",
      emptyOutDir: true,
    },
  };
});
