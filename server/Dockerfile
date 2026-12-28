FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NOTEHURTS_ENV=production \
    NOTEHURTS_HOST=0.0.0.0 \
    NOTEHURTS_PORT=8443 \
    NOTEHURTS_DB_PATH=/data/notehurts.db

RUN addgroup --system notehurts && adduser --system --ingroup notehurts notehurts

WORKDIR /app

COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r /app/server/requirements.txt

COPY shared /app/shared
COPY server /app/server

RUN mkdir -p /data && chown -R notehurts:notehurts /data /app

USER notehurts

VOLUME ["/data"]
EXPOSE 8443

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8443/api/health', timeout=4)" || exit 1

CMD ["python", "-m", "server.app"]
