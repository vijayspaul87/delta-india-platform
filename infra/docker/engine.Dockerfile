# Engine image: one image, each agent selects its module via the container command.
# Stage 1 builds the web app (web/) to static files; Node is not in the final image.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY engine ./engine
COPY api ./api
RUN uv sync --locked --no-dev
# Served by the control API under /app (api/routes/web.py looks in /app/web/dist).
COPY --from=web /web/dist ./web/dist

RUN useradd --system --uid 10001 --home /nonexistent --shell /usr/sbin/nologin engine
USER 10001
ENV PATH="/app/.venv/bin:$PATH"

CMD ["python", "-m", "engine.agents.market_data"]
