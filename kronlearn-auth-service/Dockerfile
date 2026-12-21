# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

# ===========================================
# Dockerfile para Auth Service
# Django REST Framework Authentication
# ===========================================

FROM python:3.13-slim

# Metadata
LABEL maintainer="KRONLEARN Team"
LABEL service="auth"
LABEL version="1.0"

# Environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Working directory
WORKDIR /app

# Install system dependencies (PostgreSQL, compilers, netcat for DB wait)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    netcat-traditional \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Ensure entrypoint has correct permissions
RUN chmod +x /app/entrypoint.sh

# Create non-root user and keys directory for security
RUN mkdir -p /app/keys && useradd -m -u 1000 kronlearn && chown -R kronlearn:kronlearn /app
USER kronlearn

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import requests; r = requests.get('http://localhost:8000/health', timeout=5); r.raise_for_status()" || exit 1

# Expose port
EXPOSE 8000

# Run application via entrypoint script
ENTRYPOINT ["/app/entrypoint.sh"]
