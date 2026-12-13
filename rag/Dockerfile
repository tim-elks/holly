FROM ghcr.io/astral-sh/uv:0.12.5-python3.13-trixie-slim

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

ENV PATH=/app/.venv/bin:$PATH UV_CACHE_DIR=/tmp/uv-cache PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["holly-rag"]
