/** @type {import('next').NextConfig} */

// The frontend calls a same-origin `/api/*` path (see src/lib/api.ts) and this
// rewrite forwards it to the backend from the Next server, not the browser.
// That is why the app needs no CORS preflight in normal use -- and why this
// destination, not the backend's CORS list, is what breaks on deployment if it
// stays hardcoded to localhost.
const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${BACKEND_URL}/api/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
