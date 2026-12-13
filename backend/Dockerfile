# The LogLens backend image.
# Build:  docker build -t loglens-backend ./backend
FROM python:3.12-slim

# No .pyc files, and print logs straight away instead of waiting.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install the app. "-e" (editable) keeps a single copy of the code in /app.
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir -e .

# The database migrations (they create and update the tables).
COPY alembic.ini ./
COPY migrations ./migrations

# Run as a normal user, not as root. /data is where uploads and the database live.
RUN useradd --create-home --uid 1000 loglens \
    && mkdir /data \
    && chown loglens:loglens /data
USER loglens

ENV LOGLENS_DATA_DIR=/data \
    LOGLENS_ENVIRONMENT=production

EXPOSE 8000

# "Healthy" once the API answers.
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

# Update the database, then start the server. It must stay ONE process (no --workers):
# the background worker runs inside it, and SQLite allows only one writer.
# "exec" makes uvicorn the main process, so it receives the stop signal and shuts down cleanly.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]