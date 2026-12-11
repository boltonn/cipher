import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `forbidden()` / `unauthorized()` (+ forbidden.tsx / unauthorized.tsx) for API 403 / 401 reads.
  experimental: { authInterrupts: true },
  // pdf.js's modern build needs very new browser APIs (Map.getOrInsertComputed); the legacy build polyfills them.
  turbopack: {
    resolveAlias: {
      "pdfjs-dist": "./node_modules/pdfjs-dist/legacy/build/pdf.mjs",
      "pdfjs-dist/web/pdf_viewer.mjs": "./node_modules/pdfjs-dist/legacy/web/pdf_viewer.mjs",
    },
  },
  images: {
    remotePatterns:
      process.env.NODE_ENV === "development"
        ? [
            {
              protocol: "http",
              hostname: "localhost",
              port: "8000", // your FastAPI port
              pathname: "/api/**",
            },
          ]
        : [],
  },
};

export default nextConfig;
