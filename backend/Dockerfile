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

# Copy dependency requirements
COPY requirements.txt ./

# Install Python packages
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir \
    fastapi \
    "uvicorn[standard]" \
    pydantic \
    pydantic-settings \
    "sqlalchemy>=2.0" \
    alembic \
    psycopg2-binary \
    "passlib[argon2]" \
    argon2-cffi \
    PyJWT \
    python-multipart \
    httpx \
    pytest \
    pytest-asyncio \
    Pillow \
    numpy \
    pandas \
    torch \
    torchvision \
    ultralytics \
    opencv-python-headless \
    scikit-learn

# Copy application source code
COPY backend/ ./backend/
COPY data/ ./data/
COPY scripts/ ./scripts/

# Create persistent storage directories inside container
RUN mkdir -p /app/storage/evidence /app/storage/menu /app/storage/restaurants

ENV PYTHONPATH=/app
ENV STORAGE_DIR=/app/storage

EXPOSE 8000

# Health check endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:8000/api/system/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
