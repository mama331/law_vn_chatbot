# syntax=docker/dockerfile:1.7

FROM ghcr.io/astral-sh/uv:0.8.24 AS uv

FROM python:3.14-alpine AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

RUN apk add --no-cache build-base libffi-dev openssl-dev

COPY --from=uv /uv /uvx /usr/local/bin/
COPY pyproject.toml uv.lock ./
COPY src ./src

RUN uv sync --frozen --no-dev --no-editable


FROM python:3.14-alpine AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN addgroup -S appuser && adduser -S -G appuser -h /app appuser

COPY --from=builder /app/.venv /app/.venv
COPY config ./config
COPY src ./src

USER appuser

EXPOSE 8000

CMD ["uvicorn", "be_chatbot_core.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "src", "--workers", "2"]
