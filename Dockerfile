FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FASTEMBED_CACHE_PATH=/app/data/models

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Embedding models and the vector index live in /app/data, which Compose mounts
# from the host. The first start downloads the models and builds the index.

EXPOSE 8000 8001

CMD ["sh", "-c", "uvicorn src.asgi:app --host 0.0.0.0 --port 8000 & python -m src.mcp_http"]
