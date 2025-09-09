# ──────────────────────────────────────────────────────
# Base image – Debian‑based slim with Python 3.11
# ──────────────────────────────────────────────────────
FROM python:3.11-slim-bookworm AS base

# Install cron & optional mailutils (for cron's error emails)
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends cron && \
    rm -rf /var/lib/apt/lists/*

# ──────────────────────────────────────────────────────
# Copy uv (the tiny lock‑file resolver) from the latest
# ghcr.io/astral-sh/uv:latest image
# ──────────────────────────────────────────────────────
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# ──────────────────────────────────────────────────────
# Add the application sources
# ──────────────────────────────────────────────────────
WORKDIR /app
COPY . /app

# ──────────────────────────────────────────────────────
# Install dependencies once (uses uv lockfile)
# ──────────────────────────────────────────────────────
RUN uv sync --locked 

# ──────────────────────────────────────────────────────
# Cron job – run main.py every hour (0 minute of each hour)
# ──────────────────────────────────────────────────────
RUN echo "0 * * * * uv run main.py >> /var/log/main.log 2>&1" > /etc/cron.d/run_main && \
    chmod 0644 /etc/cron.d/run_main && \
    # Apply cron syntax validation (optional)
    crontab -l >/dev/null 2>&1 || true && \
    crontab /etc/cron.d/run_main

# ──────────────────────────────────────────────────────
# Tell Docker which command to run
# ──────────────────────────────────────────────────────
# The `cron -f` keeps the container alive; cron will invoke the job.
CMD ["cron", "-f"]
