# syntax=docker/dockerfile:1.7
# One image recipe for every Python service; PACKAGE selects the workspace member.
ARG PYTHON_IMAGE=python:3.12.8-slim-bookworm

FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY libs libs
COPY services services
COPY data/generator data/generator
COPY ml ml
ARG PACKAGE
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package "${PACKAGE}" --python /usr/local/bin/python

FROM base AS runtime
# libgomp: OpenMP runtime required by LightGBM (risk_engine scoring).
# Apply Debian security updates at build time (the base tag lags them; Trivy gates HIGH/CRITICAL).
RUN apt-get update     && apt-get upgrade -y --no-install-recommends     && apt-get install -y --no-install-recommends libgomp1     && rm -rf /var/lib/apt/lists/*
# /models: embedding-model cache volume, owned by the non-root user.
RUN groupadd -g 10001 app && useradd -u 10001 -g app -m -s /usr/sbin/nologin app \
    && mkdir -p /models && chown app:app /models
WORKDIR /app
COPY --from=build --chown=app:app /app /app
COPY --chown=app:app data/categories.yaml data/categories.yaml
# Assistant knowledge base, eval suites and product catalogue (intelligence).
COPY --chown=app:app data/kb data/kb
COPY --chown=app:app data/evals data/evals
COPY --chown=app:app data/products data/products
# Render glue: URL-building entrypoint and the idempotent database bootstrap (infra/render).
COPY --chown=app:app infra/render infra/render
ENV PATH=/app/.venv/bin:$PATH
USER app
