FROM python:3.11-slim

WORKDIR /app

# lightgbm's runtime needs libgomp; nothing else here is compiled from
# source (psycopg2-binary and everything else ship wheels).
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY app ./app

RUN pip install --no-cache-dir ".[postgres]"

# Raw Rossmann CSVs + the SQLite fallback DB live here; in docker-compose
# this is a bind-mounted volume so `python -m app`'s ingest step can find
# train.csv/store.csv and the DB (if using the SQLite path) persists
# across container restarts.
VOLUME ["/app/data"]

EXPOSE 8000

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
