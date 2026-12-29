# Stage 1: Build SafarUI static SPA (includes shared SafarBackend/data/places.json)
FROM node:22-alpine AS ui-builder
WORKDIR /app
COPY SafarUI/package.json SafarUI/package-lock.json ./SafarUI/
COPY SafarBackend/data/places.json ./SafarBackend/data/places.json
RUN cd SafarUI && npm ci --no-audit --no-fund
COPY SafarUI/ ./SafarUI/
RUN cd SafarUI && npm run build

# Stage 2: Minimal Python 3.13 runtime serving FastAPI, WS (/ws/safar, /ws/voice) & built SPA
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AUTH_REQUIRED=true \
    DEMO_GUEST_ENABLED=true \
    GUEST_DAILY_LIMIT=30 \
    SARVAM_DAILY_BUDGET_INR=40 \
    SARVAM_DICTATE_MODEL=dictate-v1 \
    SARVAM_DOC_AI_MODEL=sarvam-vision-v1 \
    SARVAM_MANAGED_AGENTS_URL=https://chat.sarvamclaw.sarvam.ai \
    FORWARDED_ALLOW_IPS=127.0.0.1 \
    PORT=8000

WORKDIR /app/SafarBackend

RUN addgroup --system safar && adduser --system --ingroup safar safar

COPY SafarBackend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --chown=safar:safar SafarBackend/safar ./safar
COPY --chown=safar:safar SafarBackend/data ./data
COPY --from=ui-builder --chown=safar:safar /app/SafarUI/dist /app/SafarUI/dist

RUN chown -R safar:safar /app/SafarBackend
USER safar

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)"

# Single Uvicorn worker keeps session turn cancellation & rate-limit state consistent.
CMD ["sh", "-c", "exec uvicorn safar.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --ws-max-size 131072 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
