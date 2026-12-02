# Backend Dockerfile for FoodGuard (FastAPI + PyTorch + YOLO + DINOv2)
FROM python:3.11-slim

# Install system dependencies for OpenCV and image processing
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgl1-mesa-glx \
    libglib2.0-0 \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python packages from the pinned backend-only requirements file.
#
# This used to be a hand-written, unpinned package list inline. It had drifted
# from requirements.txt and left torch unpinned, so a rebuild could resolve a
# torch the pinned ultralytics had never been tested against -- the exact
# failure the pin exists to prevent.
COPY requirements-backend.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements-backend.txt

# Copy application source code
COPY backend/ ./backend/
COPY data/ ./data/
COPY scripts/ ./scripts/

# Migrations. The schema is Alembic's responsibility -- the app no longer
# creates tables at import time -- so these must be in the image for the
# entrypoint's `alembic upgrade head` to have anything to run.
COPY alembic.ini ./
COPY alembic/ ./alembic/

# Create persistent storage directories inside container
RUN mkdir -p /app/storage/evidence /app/storage/menu /app/storage/restaurants

ENV PYTHONPATH=/app
ENV STORAGE_DIR=/app/storage

EXPOSE 8000

# Health check endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:8000/api/system/health || exit 1

# Apply migrations, then serve. Shell form on purpose: the schema must be at
# head before the first request, and a failed migration must stop the
# container rather than letting it come up against a half-built database.
CMD ["sh", "-c", "alembic upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port 8000"]
