/** @type {import('next').NextConfig} */

// The frontend calls a same-origin `/api/*` path (see src/lib/api.ts) and this
// rewrite forwards it to the backend from the Next server, not the browser.
// That is why the app needs no CORS preflight in normal use -- and why this
// destination, not the backend's CORS list, is what breaks on deployment if it
// stays hardcoded to localhost.
//
// !! BACKEND_URL is read at BUILD time, not at run time. !!
//
// Next evaluates rewrites() during `next build` and writes the resolved
// destination into .next/routes-manifest.json; the production server reads
// that manifest and never re-runs this file. So setting BACKEND_URL on a
// *running* container has no effect -- the value baked at build time wins.
// This was previously documented here and in .env.example as a runtime
// server-side variable, which is simply not how it behaves: a container built
// without it proxied every /api call to 127.0.0.1:8000, i.e. to itself, and
// returned 500.
//
// frontend/Dockerfile therefore passes it as a build ARG, defaulting to the
// compose service name. In the hosted stack Caddy routes /api/* straight to
// the backend and this rewrite is never reached at all -- which is exactly why
// the bug could have shipped unnoticed.
const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig = {
  reactStrictMode: true,

  // Standalone output, for the Docker image.
  //
  // `next build` normally leaves a tree that only runs with the full
  // node_modules beside it (~400 MB). `standalone` traces the modules the
  // server actually imports and writes a self-contained .next/standalone
  // with its own minimal node_modules and a server.js entrypoint, which is
  // what the runner stage copies.
  //
  // This is not an optimisation -- it is required. frontend/Dockerfile copied
  // .next/standalone before this key existed, so the path was never created
  // and the image could not build at all.
  output: "standalone",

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
