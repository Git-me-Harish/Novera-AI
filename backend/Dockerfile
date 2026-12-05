# ============================================================
# STAGE 1 — Build frontend
# ============================================================
FROM node:20-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package*.json ./
# ci is faster and more reproducible than install in CI/CD
RUN npm ci
COPY frontend/ .
RUN npm run build


# ============================================================
# STAGE 2 — Backend (Python 3.12-slim, same as development and CI)
# ============================================================
FROM python:3.12-slim

# System dependencies — grouped to minimise layer count
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc g++ \
    libpq-dev postgresql-client \
    poppler-utils \
    libgl1 libglib2.0-0 libsm6 libxext6 libxrender-dev \
    libgomp1 \
    curl \
    # OCR for scanned PDF pages (PyMuPDF drives Tesseract). Add more
    # languages with tesseract-ocr-<code> and OCR_LANGUAGES, e.g. "eng+hin".
    tesseract-ocr tesseract-ocr-eng \
    # Legacy .doc files are converted to .docx headlessly, then parsed with
    # the same structure-preserving reader as .docx.
    libreoffice-writer-nogui \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Prevent pip from writing to /root which may be read-only
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install Python dependencies first (layer-cached if requirements unchanged)
COPY backend/requirements.txt .
RUN pip install --upgrade pip && \
    pip install -r requirements.txt

# Copy application code
COPY backend/ .

# Remove any __pycache__ carried over from the build context
RUN find /app -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true && \
    find /app -name "*.pyc" -delete 2>/dev/null || true

# Frontend build
COPY --from=frontend-build /frontend/dist ./frontend/dist

# Runtime directories
RUN mkdir -p data/uploads/branding data/processed logs

# Non-root user for security. The image starts as root only so start.sh can
# hand a freshly attached host disk (owned by root) to this user; it then
# drops to `novera` before running anything else. docker-compose sets
# `user: novera` directly.
RUN addgroup --system novera && adduser --system --group novera && \
    chown -R novera:novera /app && chmod -R u+rwX /app/data /app/logs

EXPOSE 8000

# Migrations, the document worker, then Gunicorn with Uvicorn workers; see
# scripts/start.sh. docker-compose overrides this with its own dev command.
CMD ["bash", "/app/scripts/start.sh"]
