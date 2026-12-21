FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Create non-root user for Cloud Run hardening
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY templates ./templates
COPY static ./static

RUN chown -R appuser:appgroup /app
USER appuser

EXPOSE 8080

# Gunicorn WSGI server listening on $PORT (1 worker x 8 threads so all requests share the in-memory OAuth token store)
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 8 --timeout 120 --access-logfile - --error-logfile - app.main:app"]
