# ==============================================================================
# Dockerfile for ArenaX P4 Multiplayer Game Arena & WeChat Communication Portal
# ==============================================================================

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Install system utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    net-tools \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY . /app/

# Expose ports:
# 8040: Web Gateway & Static WeChat UI
# 8888: Backend TCP Game & Chat Engine
EXPOSE 8040 8888

# Healthcheck for Web Gateway
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -f http://localhost:8040/api/status || exit 1

# Start both TCP server and Web gateway via start_all.py or runner
CMD ["python", "start_all.py"]
