# Uma imagem para kixi-api, kixi-worker e kixi-scheduler (muda só o comando).
# O alvo `gateway` (kixi-bank-gateway) junta o binário gpg, preciso para o python-gnupg.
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
# O IP do cliente (auditoria, limites por IP) só vem do X-Forwarded-For quando o pedido chega
# do proxy de confiança. FORWARDED_ALLOW_IPS (lido pelo Uvicorn) tem de ter o IP do proxy na
# VPS, nunca "*": com "*", qualquer cliente falsifica o IP. O valor por omissão só confia
# no próprio contentor.
ENV FORWARDED_ALLOW_IPS=127.0.0.1
CMD ["uvicorn", "kixi.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# kixi-bank-gateway: `docker build --target gateway`. Só este processo tem rede para o banco.
FROM base AS gateway
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/*
USER kixi
CMD ["celery", "-A", "kixi_bank_gateway.worker", "worker", "-Q", "gateway", "-B", \
     "-s", "/tmp/celerybeat-gateway", "-l", "info"]

# Alvo por omissão (o último): kixi-api, kixi-worker e kixi-scheduler, sem o gpg.
FROM base AS app
