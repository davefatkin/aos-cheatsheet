FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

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
