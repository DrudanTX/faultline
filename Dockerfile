FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
FROM python:3.12-slim
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY faultline ./faultline
RUN uv sync --locked --no-dev --extra console --extra yaml
RUN useradd -M -u 10001 faultline && install -d -o faultline /data
USER faultline
ENV FAULTLINE_DB=/data/runs.db
EXPOSE 8765
CMD ["/app/.venv/bin/uvicorn", "faultline.api:app", "--host", "0.0.0.0", "--port", "8765", "--no-proxy-headers", "--no-access-log"]
