import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async headers() {
    return ["/auth/mcp-sign-in", "/auth/mcp-consent"].map(source => ({
      source,
      headers: [{ key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
                { key: "Referrer-Policy", value: "no-referrer" }],
    }));
  },
  /* config options here */
  allowedDevOrigins: ["127.0.0.1"],
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
