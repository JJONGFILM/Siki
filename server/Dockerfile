FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

COPY pyproject.toml ./
COPY src ./src

RUN uv sync --no-dev --extra stt-local

ENV PATH="/app/.venv/bin:$PATH"
ENV SIKI_DATA_DIR=/data
ENV SIKI_HOST=0.0.0.0
ENV SIKI_PORT=8765

VOLUME ["/data"]
EXPOSE 8765

CMD ["uvicorn", "siki.main:app", "--host", "0.0.0.0", "--port", "8765"]
