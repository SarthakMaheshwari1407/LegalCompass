# syntax=docker/dockerfile:1.7
# The Next.js app. Build once per portal: PORTAL_MODE=public (default) or admin.
#
# NEXT_PUBLIC_* values are compiled into the browser code, so the build needs
# the web env file. It is mounted as a build secret (id "web_env"): the
# values are used by `next build` and never stored in an image layer.

# --- dependencies ------------------------------------------------------------
FROM node:22.11.0-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# --- build -----------------------------------------------------------------
FROM node:22.11.0-alpine AS build
WORKDIR /app
ARG PORTAL_MODE=public
# Demo sign-in cards (lib/demo.ts). A private deployment builds with false.
ARG NEXT_PUBLIC_DEMO_MODE=false
ENV PORTAL_MODE=$PORTAL_MODE \
    NEXT_PUBLIC_DEMO_MODE=$NEXT_PUBLIC_DEMO_MODE \
    NEXT_OUTPUT=standalone \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN --mount=type=secret,id=web_env,target=/app/.env.production.local \
    npx next build
# The standalone server expects its static files next to it, in the same
# dist directory the build used (.next or .next-admin).
RUN DIST=$([ "$PORTAL_MODE" = admin ] && echo .next-admin || echo .next) \
 && cp -r "$DIST/static" "$DIST/standalone/$DIST/static" \
 && cp -r public "$DIST/standalone/public" \
 && mv "$DIST/standalone" /standalone

# --- runtime: only the self-contained server, not root -----------------------
FROM node:22.11.0-alpine
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
COPY --from=build --chown=node:node /standalone ./
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:3000/', {redirect: 'manual'}).then(r => process.exit(r.status < 500 ? 0 : 1), () => process.exit(1))"
CMD ["node", "server.js"]
