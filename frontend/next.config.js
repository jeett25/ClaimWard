/** @type {import('next').NextConfig} */

// The frontend calls a same-origin `/api/*` path (see src/lib/api.ts) and this
// rewrite forwards it to the backend from the Next server, not the browser.
// That is why the app needs no CORS preflight in normal use -- and why this
// destination, not the backend's CORS list, is what breaks on deployment if it
// stays hardcoded to localhost.
const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig = {
  reactStrictMode: true,

  // Production builds can be sent to their own directory.
  //
  // `next dev` and `next build` both write to `.next` by default, so running a
  // build while a dev server is up leaves the two sharing one directory with
  // two different chunk manifests. The dev server then asks for a chunk the
  // build replaced and the request dies with
  // `Cannot find module './NNN.js'` until the dev server is restarted.
  //
  // Verification builds set NEXT_DIST_DIR so they never touch a running dev
  // server's output.
  distDir: process.env.NEXT_DIST_DIR || ".next",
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
