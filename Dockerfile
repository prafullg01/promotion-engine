FROM python:3.14-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN useradd --create-home --uid 1000 app

# App image: engine + store + api only (no tests, no harness).
FROM base AS app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY engine ./engine
COPY store ./store
COPY api ./api
USER app
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --retries=10 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
# Worker processes per replica come from WEB_CONCURRENCY (uvicorn's default source).
ENV WEB_CONCURRENCY=2
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# Harness/test image: everything, plus dev dependencies.
FROM base AS harness
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt
COPY --chown=app:app . .
USER app
CMD ["python", "-m", "pytest"]
