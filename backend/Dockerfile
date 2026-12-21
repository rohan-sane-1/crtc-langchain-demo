# syntax=docker/dockerfile:1.7
# Backend image (deploy-architecture.md section 2). No tesseract/soffice here on purpose:
# parsing hostile files happens in the isolated doctools container (decision 003).
ARG PYTHON_IMAGE=python:3.13-slim-trixie
ARG UV_VERSION=0.9.30

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# ---------------------------------------------------------------- deps: runtime venv
FROM ${PYTHON_IMAGE} AS deps
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# ---------------------------------------------------------------- base: runtime image
FROM ${PYTHON_IMAGE} AS base
# Pick up Debian security fixes that landed after the base image was published.
RUN apt-get update && apt-get -y --no-install-recommends upgrade && rm -rf /var/lib/apt/lists/*
# pip is not needed at runtime (packages come from uv in the deps stage); its vendored copies of
# msgpack/urllib3/setuptools only trigger scanner findings.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip* /usr/local/bin/pip*
COPY --from=uv /uv /uvx /bin/
# supercronic: container cron for the scheduler service (D4). Pinned; ADD verifies the checksum.
ARG SUPERCRONIC_VERSION=v0.2.51
ARG SUPERCRONIC_SHA256=cc232108374e8e2b537045f2d5eaa1229f619db314c3ba6a14d38b35dc0aa123
ADD --checksum=sha256:${SUPERCRONIC_SHA256} --chmod=0755     https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-amd64     /usr/local/bin/supercronic
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    HF_HOME=/opt/hf \
    DATA_DIR=/data
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/logs /data /opt/hf \
    && chown 10001:10001 /app/logs /data
WORKDIR /app
# Code, venv and the model cache stay root-owned: the runtime user cannot edit them (review M1).
COPY --from=deps /app/.venv /app/.venv

# Bake the embedding model in at build time (needs egress to Hugging Face once). Vectors in
# Postgres depend on it; the resolved commit is recorded in /opt/hf/MODEL_REVISION.
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('${EMBEDDING_MODEL}')" \
    && python -c "import os,pathlib;d=pathlib.Path('/opt/hf/hub/models--'+'${EMBEDDING_MODEL}'.replace('/','--')+'/refs/main');pathlib.Path('/opt/hf/MODEL_REVISION').write_text(d.read_text().strip())" \
    && chmod -R a+rX /opt/hf
ENV HF_HUB_OFFLINE=1

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY --chmod=0755 scripts ./scripts

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD ["python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"]
# One worker only: rate limits and sync slots live in process (app/ratelimit.py).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

# ---------------------------------------------------------------- test: + dev group + tests
FROM base AS test
USER root
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_COMPILE_BYTECODE=1 uv sync --frozen --no-install-project && chown -R 10001:10001 /app/.venv && chown 10001:10001 /app
COPY --chown=10001:10001 tests ./tests
ENV UV_FROZEN=1 UV_CACHE_DIR=/tmp/uv-cache
USER 10001:10001
HEALTHCHECK NONE
CMD ["uv", "run", "pytest", "-q"]

# Default target = runtime image.
FROM base AS runtime
