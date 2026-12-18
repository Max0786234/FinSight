# One image for the pipeline, the API and the dashboard.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first so code changes do not invalidate this layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml alembic.ini app.py main.py ./
COPY finsight ./finsight
COPY sql ./sql
COPY config ./config
COPY migrations ./migrations
RUN pip install --no-deps . \
    && useradd --create-home --uid 10001 finsight \
    && mkdir -p /app/data /sec \
    && chown -R finsight:finsight /app/data

USER finsight
ENV FINSIGHT_SEC_ROOT=/sec \
    FINSIGHT_DATA_DIR=/app/data \
    FINSIGHT_LOG_FORMAT=json

EXPOSE 8000 8501
CMD ["python", "-m", "finsight.pipeline", "--help"]
