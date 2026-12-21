FROM node:24-alpine AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 WEB_DIR=/app/web/out
RUN pip install --no-cache-dir uv==0.10.6
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=180 uv sync --frozen --no-dev --link-mode=copy
ENV PATH="/app/backend/.venv/bin:$PATH"
COPY backend/ ./
COPY --from=web /web/out /app/web/out
USER 10001
EXPOSE 8000
CMD ["sh", "start.sh"]
