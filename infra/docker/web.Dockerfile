# syntax=docker/dockerfile:1.7
# Aurora web: Vite build served by nginx, which also proxies /api and /auth to the BFF so the
# session cookie stays same-origin (no tokens in the browser).
FROM node:20.19-alpine AS build
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY apps/web/package.json apps/web/
COPY packages/ui/package.json packages/ui/
COPY packages/api-client/package.json packages/api-client/
COPY packages/analytics-sdk/package.json packages/analytics-sdk/
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile --filter "@aurora/web..."
COPY packages packages
COPY apps/web apps/web
ARG VITE_ENV=prod
ENV VITE_ENV=${VITE_ENV}
RUN pnpm --filter @aurora/web exec vite build

FROM nginxinc/nginx-unprivileged:1.27-alpine
# Apply Alpine security updates at build time (the base tag lags them; Trivy gates HIGH/CRITICAL),
# then drop back to the image's unprivileged nginx user.
USER root
RUN apk upgrade --no-cache
USER 101
COPY infra/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/apps/web/dist /usr/share/nginx/html
EXPOSE 8000
