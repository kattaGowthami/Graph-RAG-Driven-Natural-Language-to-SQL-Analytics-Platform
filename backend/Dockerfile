# Backend image: FastAPI + LangGraph agents.
# Build:  docker build -t nl2sql-backend ./backend
# Run:    docker run -p 8000:8000 --env-file backend/.env nl2sql-backend
# All settings come from environment variables (see backend/.env.example); .env is never copied into the image.

FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# 1) Dependencies only (cached until pyproject.toml / uv.lock change). No dev or notebook packages.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-install-project

# 2) Application code, metadata and the data-loading scripts.
COPY app ./app
COPY metadata ./metadata
COPY sql ./sql
COPY scripts ./scripts

RUN useradd --create-home --uid 10001 appuser
USER appuser

# Hosting platforms (Render, Cloud Run, ...) pass the port in $PORT; locally it defaults to 8000.
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
