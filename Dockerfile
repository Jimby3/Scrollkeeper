FROM python:3.11-slim

# System deps: audio processing + Node.js
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg libopus0 curl ca-certificates \
        build-essential python3-dev \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Node deps
COPY node-bot/package*.json node-bot/
RUN cd node-bot && npm install --omit=dev

# App code (config.toml is bind-mounted at runtime, not baked in)
COPY . .
