/**
 * Static export (ADR-033): one client-rendered bundle serves the PWA, Capacitor and Electron.
 * Django is the only server. Do not add route handlers that read requests, server actions,
 * proxy/middleware, rewrites, redirects or headers: they cannot run in a static export.
 *
 * @type {import('next').NextConfig}
 */
const nextConfig = {
  output: "export",
  // `/login/` → `login/index.html`: works from any static host and from file-based
  // origins (Capacitor, Electron) without server rewrites.
  trailingSlash: true,
  images: { unoptimized: true },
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
