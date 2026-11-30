# Duas imagens a partir do mesmo código (M4, isolamento):
#   - `app` (alvo por omissão, o último): kixi-api, kixi-worker e kixi-scheduler. Sem o extra
#     `gateway` (paramiko, python-gnupg, minio), sem gpg e sem o pacote kixi_bank_gateway.
#   - `gateway`: kixi-bank-gateway, o único processo com rede para o banco. Com gpg e o extra
#     `gateway`, sem o pacote kixi nem o simulador do banco.
# Versões fixas (L5); atualizar de propósito, com o pip-audit e os testes a correr.
FROM python:3.12.16-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --upgrade pip \
    && useradd --system --uid 10001 kixi

# kixi-bank-gateway: `docker build --target gateway`.
FROM base AS gateway
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/* \
    && pip install ".[gateway]" \
    && python -c "import importlib.util as u, shutil, pathlib; \
shutil.rmtree(u.find_spec('kixi').submodule_search_locations[0]); \
pathlib.Path(u.find_spec('kixi_bank_gateway').submodule_search_locations[0], \
'simulador.py').unlink()" \
    && rm -rf /app/src
# O simulador recusa importar-se com esta marca (L7), mesmo que alguém o copie para cá.
ENV GATEWAY_IMAGEM=producao
USER kixi
CMD ["celery", "-A", "kixi_bank_gateway.worker", "worker", "-Q", "gateway", "-B", \
     "-s", "/tmp/celerybeat-gateway", "-l", "info"]

# Alvo por omissão (o último): kixi-api, kixi-worker e kixi-scheduler.
FROM base AS app
RUN pip install . \
    && python -c "import importlib.util as u, shutil; \
shutil.rmtree(u.find_spec('kixi_bank_gateway').submodule_search_locations[0])" \
    && rm -rf /app/src
COPY alembic.ini ./
COPY migrations ./migrations
USER kixi
EXPOSE 8000
# O IP do cliente (auditoria, limites por IP) só vem do X-Forwarded-For quando o pedido chega
# do proxy de confiança. FORWARDED_ALLOW_IPS (lido pelo Uvicorn) tem de ter o IP do proxy na
# VPS, nunca "*": com "*", qualquer cliente falsifica o IP. O valor por omissão só confia
# no próprio contentor.
ENV FORWARDED_ALLOW_IPS=127.0.0.1
CMD ["uvicorn", "kixi.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
