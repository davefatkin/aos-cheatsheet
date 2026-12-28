FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a

RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium-headless-shell poppler-utils fonts-urw-base35 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml aliases.toml ./
COPY aoscs/ aoscs/
COPY templates/ templates/

# Everything you work with (list, overrides, core rules, cache, and PDFs) lives in the mounted /data folder.
ENV CHROME_BIN=/usr/bin/chromium-headless-shell \
    AOSCS_LOCAL=/data \
    AOSCS_CACHE=/data/.cache \
    AOSCS_OUT=/data/out \
    HOME=/tmp \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /data
ENTRYPOINT ["python", "-m", "aoscs"]
CMD ["--help"]
