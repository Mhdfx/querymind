# QueryMind backend (FastAPI + uvicorn). Build from the REPO ROOT so benchmark/ is available
# (demo mode and few-shot seeding read benchmark/*.jsonl):
#   docker build -f backend/Dockerfile -t querymind-backend .
# docker-compose.yml does this for you.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/backend/.venv

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

# Unprivileged runtime user.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app/backend

# 1) dependencies only (cached layer while the code changes)
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# 2) application code + benchmark files
COPY backend/app ./app
COPY benchmark /app/benchmark

# data/ holds the demo DB (built on first boot, ~9 MB, a few seconds), uploads and the dev JWT key.
RUN mkdir -p /app/backend/data/uploads /app/benchmark/results \
 && chown -R app:app /app/backend/data /app/benchmark/results

ENV PATH="/app/backend/.venv/bin:${PATH}"
USER app

VOLUME ["/app/backend/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
