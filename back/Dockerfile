# Uma imagem para kixi-api, kixi-worker e kixi-scheduler (muda só o comando).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --upgrade pip && pip install ".[gateway]"

COPY alembic.ini ./
COPY migrations ./migrations

RUN useradd --system --uid 10001 kixi
USER kixi

EXPOSE 8000
CMD ["uvicorn", "kixi.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
