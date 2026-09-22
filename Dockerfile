# =============================================================================
# Dockerfile — BOSS FastAPI Backend
# Target platform: Render (Docker runtime)
# Python package manager: pip (no build system)
# =============================================================================

# ── Stage 1: base image ──────────────────────────────────────────────────────
# slim keeps the image small; bookworm is the current stable Debian 12 release.
# Bullseye (Debian 11) reached EOL in June 2024 — its mirrors return 404 on Render.
FROM python:3.11-slim-bookworm AS base

# Prevent Python from writing .pyc files and enable unbuffered stdout/stderr
# so container logs appear in real-time in Render's log viewer.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Suppress pip version warnings inside the container
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# ── Stage 2: system dependencies ─────────────────────────────────────────────
FROM base AS system-deps

# libmagic1      → python-magic (file-type detection used by unstructured)
# libgomp1       → OpenMP runtime required by PyTorch, numba, and faiss-cpu
# libpq-dev      → psycopg[binary] C extension (PostgreSQL client library)
# build-essential→ compiles any C-extension wheels that ship without a binary
# git            → GitPython (already in requirements.txt)
# curl           → useful for Render health-check scripts / debugging
RUN apt-get update && apt-get install -y --no-install-recommends \
        libmagic1 \
        libgomp1 \
        libpq-dev \
        build-essential \
        git \
        curl \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# ── Stage 3: Python dependencies ─────────────────────────────────────────────
FROM system-deps AS python-deps

WORKDIR /app

# Copy only the requirements file first so that Docker can cache this layer.
# The heavy pip install only re-runs when requirements.txt changes.
COPY requirements.txt .

# Install all Python dependencies.
# torch ships CPU-only wheels from the official index — no separate index
# needed for the CPU variant in requirements.txt.
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# ── Stage 4: application ──────────────────────────────────────────────────────
FROM python-deps AS app

WORKDIR /app

# Copy the application source code.
# .dockerignore excludes .env, venv/, __pycache__/, uploaded_docs/, etc.
COPY . .

# Create the ephemeral upload/FAISS scratch directory at build time so the
# process can write to it without needing to create it at runtime.
# This directory is intentionally NOT persisted between deploys (Render's
# ephemeral filesystem); PDFs are re-fetched from Supabase Storage on demand.
RUN mkdir -p uploaded_docs backend/uploaded_docs

# ── Runtime configuration ─────────────────────────────────────────────────────
# Render injects $PORT at container startup. The CMD below passes it through
# to uvicorn's --port flag via a shell so the variable is expanded correctly.
# 0.0.0.0 is required; 127.0.0.1 is not reachable from Render's load balancer.

# Run as a non-root user for security best-practice.
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

# Expose a documentation port (Render ignores EXPOSE and uses $PORT instead,
# but this is useful for local `docker run -p` testing).
EXPOSE 8000

# The backend package uses relative imports throughout (from .module import ...),
# so it MUST be started as a Python package, not as a plain script.
# uvicorn's --app-dir flag is not used here because the project root is /app
# and `backend` is a package inside it — the standard invocation below works.
CMD ["sh", "-c", "uvicorn backend.server:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
