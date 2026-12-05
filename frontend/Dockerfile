# Frontend image for ClaimWard (Next.js 14 App Router).
#
# Rewritten 2026-12-05. The previous version could not build at all:
#
#   COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./ || true
#
# `COPY` does not run a shell, so `||` and `true` were read as two more source
# arguments; and `.next/standalone` did not exist, because next.config.js had
# no `output: "standalone"`. Both are fixed -- the config key is now set, and
# this file copies the three things a standalone server needs and nothing else.
#
# Build from the REPOSITORY ROOT, not from frontend/:
#   docker build -f frontend/Dockerfile -t claimward-frontend .

# ── deps ──────────────────────────────────────────────────────────
FROM node:20-alpine AS deps
WORKDIR /app
# package-lock.json is copied too, and `npm ci` is used rather than
# `npm install`: ci installs the locked tree exactly and fails if the lock
# file disagrees with package.json. `npm install` would silently resolve newer
# versions at build time, so two builds of the same commit could differ.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# ── builder ───────────────────────────────────────────────────────
FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY frontend/ ./
ENV NEXT_TELEMETRY_DISABLED=1
# Deliberately unset here: distDir must stay the default ".next" inside the
# image, or the standalone output lands somewhere this file does not copy from.
ENV NEXT_DIST_DIR=".next"

# Where /api/* is proxied to. A BUILD argument, not a runtime variable,
# because Next resolves rewrites() during `next build` and bakes the result
# into routes-manifest.json -- a runtime BACKEND_URL is silently ignored and
# the container proxies to itself.
#
# The default is the compose service name, which is `backend` in both
# docker-compose.yml and deploy/docker-compose.prod.yml, so the image is
# correct out of the box. In the hosted stack Caddy intercepts /api/* before
# Next sees it, so this is a fallback there rather than the live path.
ARG BACKEND_URL=http://backend:8000
ENV BACKEND_URL=${BACKEND_URL}

RUN npm run build

# ── runner ────────────────────────────────────────────────────────
FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

RUN addgroup --system --gid 1001 nodejs \
 && adduser --system --uid 1001 nextjs

# The standalone server and its traced, minimal node_modules. This replaces
# copying the whole 400 MB node_modules tree the old file shipped.
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
# Static assets are deliberately NOT part of standalone output and must be
# copied separately -- without these two lines the app serves HTML with no CSS
# or JS, which looks like a broken deployment rather than a missing COPY.
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs

EXPOSE 3000
# server.js reads PORT and HOSTNAME from the environment. The old image ran
# `npm start` -> `next start -p 3000`, which hardcodes the port and ignores a
# platform-injected $PORT, so the container would look dead to any host that
# assigns one.
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

# No HEALTHCHECK here: node:20-alpine has neither curl nor wget, and adding a
# package just to poll ourselves is not worth a layer. Caddy is the thing that
# must see the frontend as up, and compose depends_on covers ordering.

CMD ["node", "server.js"]
