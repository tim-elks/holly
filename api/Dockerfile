FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.12.5

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev && mkdir -p /data && chown 65532:65532 /data

EXPOSE 8080
USER 65532:65532
CMD ["uv", "run", "--no-sync", "uvicorn", "holly_api.main:app", "--host", "0.0.0.0", "--port", "8080"]
