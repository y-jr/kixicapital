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
# O IP do cliente (auditoria, limites por IP) só vem do X-Forwarded-For quando o pedido chega
# do proxy de confiança. FORWARDED_ALLOW_IPS (lido pelo Uvicorn) tem de ter o IP do proxy na
# VPS, nunca "*": com "*", qualquer cliente falsifica o IP. O valor por omissão só confia
# no próprio contentor.
ENV FORWARDED_ALLOW_IPS=127.0.0.1
CMD ["uvicorn", "kixi.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
