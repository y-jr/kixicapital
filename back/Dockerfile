# Duas imagens a partir do mesmo código (M4, isolamento):
#   - `app` (alvo por omissão, o último): kixi-api, kixi-worker e kixi-scheduler. Sem o extra
#     `gateway` (paramiko, python-gnupg, minio), sem gpg e sem o pacote kixi_bank_gateway.
#   - `gateway`: kixi-bank-gateway, o único processo com rede para o banco. Com gpg e o extra
#     `gateway`, sem o pacote kixi nem o simulador do banco.
#
# Dependências: SÓ dos locks com hashes (back/requirements/*.txt, gerados por
# back/requirements/atualizar.sh a partir do pyproject.toml), instaladas com --require-hashes.
# Nada é descarregado sem hash: o projeto é empacotado numa etapa à parte (`wheel`), com o
# hatchling também do lock, e instalado nas imagens finais com --no-deps. Atualizar os locks de
# propósito, com os testes, o pip-audit e o Trivy a correr (revisão de segurança S6, M4).
#
# A base fica fixada pela etiqueta; as correções de segurança do Debian entram em cada build
# (`apt-get upgrade`) e o pip sai das imagens finais (não é preciso em runtime e o SBOM que
# traz declara o pkg_resources do setuptools 70.3.0, CVE-2025-47273). O Trivy na CI falha
# com HIGH/CRITICAL que tenham correção (.github/workflows/seguranca.yml).
FROM python:3.12.16-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 kixi

# Wheel do projeto (desta etapa só a wheel passa para as imagens finais).
FROM base AS wheel
COPY requirements/build.txt ./requirements/
RUN pip install --require-hashes -r requirements/build.txt
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --no-deps --no-build-isolation --wheel-dir /wheels .

# kixi-bank-gateway: `docker build --target gateway`.
FROM base AS gateway
COPY requirements/gateway.txt ./requirements/
COPY --from=wheel /wheels /wheels
# Retira o pacote kixi e o simulador (fonte e .pyc) e confirma que os XSD do ISO 20022 estão na
# imagem e carregam: se faltarem, falha o build e não o primeiro lote.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --require-hashes -r requirements/gateway.txt \
    && pip install --no-deps /wheels/*.whl \
    && python -c "import importlib.util as u, shutil, pathlib; \
shutil.rmtree(u.find_spec('kixi').submodule_search_locations[0]); \
p = pathlib.Path(u.find_spec('kixi_bank_gateway').submodule_search_locations[0]); \
(p / 'simulador.py').unlink(); \
[f.unlink() for f in (p / '__pycache__').glob('simulador.*.pyc')]" \
    && python -c "from kixi_bank_gateway.formato_iso20022 import MENSAGENS, esquema; \
[esquema(m) for m in MENSAGENS]" \
    && pip uninstall -y -q pip \
    && rm -rf /wheels /app/requirements
# O simulador recusa importar-se com esta marca (L7), mesmo que alguém o copie para cá.
ENV GATEWAY_IMAGEM=producao
USER kixi
CMD ["celery", "-A", "kixi_bank_gateway.worker", "worker", "-Q", "gateway", "-B", \
     "-s", "/tmp/celerybeat-gateway", "-l", "info"]

# Alvo por omissão (o último): kixi-api, kixi-worker e kixi-scheduler.
FROM base AS app
COPY requirements/app.txt ./requirements/
COPY --from=wheel /wheels /wheels
RUN pip install --require-hashes -r requirements/app.txt \
    && pip install --no-deps /wheels/*.whl \
    && python -c "import importlib.util as u, shutil; \
shutil.rmtree(u.find_spec('kixi_bank_gateway').submodule_search_locations[0])" \
    && pip uninstall -y -q pip \
    && rm -rf /wheels /app/requirements
COPY alembic.ini ./
COPY migrations ./migrations
USER kixi
EXPOSE 8000
# O IP do cliente (auditoria, limites por IP) só vem do X-Forwarded-For quando o pedido chega
# do proxy de confiança. FORWARDED_ALLOW_IPS (lido pelo Uvicorn) tem de ter o IP do proxy na
# VPS, nunca "*": com "*", qualquer cliente falsifica o IP. O valor por omissão só confia
# no próprio contentor.
#
# Processos e keep-alive (teste de carga TC-23, RNF-03):
# - KIXI_WEB_WORKERS processos Uvicorn (4 por omissão; ~1 por vCPU da VPS);
# - KIXI_WEB_KEEPALIVE (75 s) tem de ser MAIOR do que o keepalive do Caddy para o upstream
#   (30 s, infra/caddy/Caddyfile): senão o Uvicorn fecha ligações que o Caddy ainda reutiliza
#   e saem 502 esporádicos.
# --no-access-log: o log de acesso é o do Caddy (JSON, sem query string nem credenciais);
# o do Uvicorn repetia cada pedido com a query string (revisão de segurança pós-S6, M2.3).
ENV FORWARDED_ALLOW_IPS=127.0.0.1 KIXI_WEB_WORKERS=4 KIXI_WEB_KEEPALIVE=75
CMD ["sh", "-c", "exec uvicorn kixi.main:app --host 0.0.0.0 --port 8000 --proxy-headers --workers \"$KIXI_WEB_WORKERS\" --timeout-keep-alive \"$KIXI_WEB_KEEPALIVE\" --no-access-log"]
