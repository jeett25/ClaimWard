# Backend image for ClaimWard (FastAPI + 3x YOLOv11s + DINOv2 ViT-B/14).
#
# Build from the REPOSITORY ROOT:
#   docker build -f backend/Dockerfile -t claimward-backend .
#
# Three things in here are deployment-critical and were wrong or absent before:
#
#  1. torch is installed from PyTorch's CPU index. `pip install torch==2.13.0`
#     from PyPI on linux/amd64 pulls the CUDA build and the whole NVIDIA wheel
#     set -- roughly 5-7 GB of image for a deployment with no GPU.
#  2. DINOv2 is downloaded at BUILD time, not first use. package_verifier
#     fetches it through torch.hub, so without this the first complaint on a
#     cold container pays a ~330 MB download -- which ML_RETRAINING_NOTES 5.4
#     records as long enough to expire a capture token -- and the deployment
#     depends on GitHub being reachable at runtime.
#  3. Python 3.12, matching the venv and the 284-test suite. This image was
#     3.11, so it shipped an interpreter the tests had never run on.

FROM python:3.12-slim AS base

# libgl1 and libglib2.0-0 are OpenCV's runtime shared libraries; libgomp1 is
# the OpenMP runtime torch links against. curl is for the HEALTHCHECK.
# (libgl1-mesa-glx, used before, no longer exists in current Debian -- libgl1
# is the package that provides libGL.so.1 on both bookworm and trixie.)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    STORAGE_DIR=/app/storage \
    TORCH_HOME=/opt/torch

# ── Python dependencies ───────────────────────────────────────────
# Two steps on purpose. torch and torchvision come from the CPU index first;
# requirements-backend.txt pins the same versions, so when pip reads it those
# two are already satisfied and it does not reach PyPI for them. Installing the
# requirements file alone would resolve the CUDA wheels instead.
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir \
        --index-url https://download.pytorch.org/whl/cpu \
        torch==2.13.0 torchvision==0.28.0

COPY requirements-backend.txt ./
RUN pip install --no-cache-dir -r requirements-backend.txt

# ── Bake DINOv2 into the image ────────────────────────────────────
# MODEL_NAME here must stay in step with backend/siamese/package_verifier.py.
# If they diverge the app still works -- it just silently downloads the real
# one at runtime, which is the behaviour this layer exists to prevent.
RUN python -c "import torch; torch.hub.load('facebookresearch/dinov2', 'dinov2_vitb14_reg', trust_repo=True, skip_validation=True)" \
 && chmod -R a+rX /opt/torch

# ── Application source ────────────────────────────────────────────
# backend/ carries the three trained best.pt weights (18 MB each) and
# siamese/data/hybrid_config.json, the fitted threshold. .dockerignore keeps
# the .pt feature caches out.
COPY backend/ ./backend/
COPY scripts/ ./scripts/
COPY alembic.ini ./
COPY alembic/ ./alembic/

# Only the demonstration photographs, NOT all of data/. The old image did
# `COPY data/ ./data/`, which would have baked in data/siamese/ -- 889 MB of
# hand-photographed package images that are training data and are never read
# on the request path. scripts/seed_data.py reads this one directory to copy
# menu photographs into storage.
COPY data/mega-project-display-data/ ./data/mega-project-display-data/

COPY deploy/backend-entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

# ── Runtime user ──────────────────────────────────────────────────
# Not root. The container writes uploaded evidence to /app/storage, so an
# image-level compromise should not also own the filesystem.
RUN useradd --create-home --uid 10001 claimward \
 && mkdir -p /app/storage/evidence /app/storage/menu /app/storage/restaurants \
 && chown -R claimward:claimward /app/storage
USER claimward

EXPOSE 8000

# start-period is 180s, not 15s. With WARM_MODELS_AT_STARTUP=true the process
# loads three YOLO models and DINOv2 before it serves anything, and a short
# start-period marks a correctly-booting container unhealthy -- which on most
# hosts means it gets killed and restarted forever.
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=3 \
  CMD curl -fsS http://localhost:8000/api/system/health || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
