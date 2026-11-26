# SecureC Exam admin portal: static files served by nginx.
#
# Build from the repository root:
#   docker build -f infrastructure/docker/admin-web.Dockerfile -t securec/admin-web:0.1.0 .
#
# The portal is built to call the API on ITS OWN ORIGIN (VITE_API_BASE_URL is
# empty; see apps/admin-web/src/services/config.ts). Whatever serves this
# container must therefore forward /api to the backend:
#   production   infrastructure/nginx/nginx.conf (the reverse proxy)
#   development  infrastructure/nginx/admin-dev.conf (mounted by docker-compose.yml)
# Building for an API on another origin would also need a different
# Content-Security-Policy header in infrastructure/nginx/admin-static.conf.
#
# STATUS: written but not built during development.

FROM node:24-bookworm-slim AS build
WORKDIR /repo

# The manifests of EVERY workspace, exactly as package-lock.json describes them.
# `npm ci` refuses to install when a workspace manifest and the lock file
# disagree, so the desktop application's real package.json is copied too (its
# sources are not). Nothing of the desktop application is installed: the
# install below is limited to the portal and the shared packages.
COPY package.json package-lock.json ./
COPY apps/student-desktop/package.json ./apps/student-desktop/package.json
COPY packages ./packages
COPY apps/admin-web ./apps/admin-web

ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 \
    ELECTRON_SKIP_BINARY_DOWNLOAD=1
RUN npm ci --no-audit --no-fund --include-workspace-root \
      --workspace @securec/admin-web \
      --workspace @securec/shared-types \
      --workspace @securec/shared-validation

# Same-origin API: the proxy in front of this container serves both the portal and /api.
ENV VITE_API_BASE_URL=""
RUN npm run build -w @securec/admin-web

# The stable nginx branch (1.27 was a mainline branch that ended in April 2025).
# Keep the "-alpine" variant: the Compose health check uses the curl it ships.
FROM nginx:1.30-alpine
COPY infrastructure/nginx/admin-static.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/admin-web/dist /usr/share/nginx/html
EXPOSE 8080
