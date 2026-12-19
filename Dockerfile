FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    MATRIXAPI_DATA_DIR=/data

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY packages packages
COPY examples examples

RUN uv sync --frozen --no-dev \
    && useradd --create-home --uid 10001 matrixapi \
    && mkdir -p /data \
    && chown -R matrixapi:matrixapi /app /data

ENV PATH="/app/.venv/bin:$PATH"

USER matrixapi

VOLUME ["/data"]
EXPOSE 33217

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:33217/healthz', timeout=2)"

CMD ["sh", "-c", "alembic -c packages/backend/alembic.ini upgrade head && matrixapi --data-dir /data --host 0.0.0.0 --port 33217 --no-reload"]
