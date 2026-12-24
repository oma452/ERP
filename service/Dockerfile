# Build from the repository root:  docker build -f service/Dockerfile -t factory-api .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/service \
    ERP_SEED_PATH=/app/demo/factory_seed.json \
    ERP_DATABASE_URL=sqlite:////data/factory.db

WORKDIR /app

# dependencies first, so a code change does not rebuild them
COPY service/requirements.txt /app/service/requirements.txt
RUN pip install --no-cache-dir -r /app/service/requirements.txt

# the validation engine is installed as a package, exactly as CI installs it
COPY validation /app/validation
RUN pip install --no-cache-dir /app/validation

COPY demo /app/demo
COPY service /app/service

RUN useradd --create-home app && mkdir -p /data && chown -R app:app /data /app

USER app

WORKDIR /app/service
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=25s --retries=6 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
