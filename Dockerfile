FROM python:3.12-slim AS base

WORKDIR /app

# System deps for psycopg2/bcrypt build if wheels aren't available for
# the target platform; kept minimal.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Never run the app as root in production.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Run migrations, then start with a real worker count -- NEVER
# `uvicorn --reload` in production. Alembic runs before the server
# starts so the app never boots against a stale schema.
CMD alembic upgrade head && \
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
