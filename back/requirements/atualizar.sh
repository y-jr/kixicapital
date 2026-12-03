#!/usr/bin/env bash
# Locks com hashes das dependências Python (revisão de segurança S6, M4). O pyproject.toml
# declara intervalos (>=); o que se instala nas imagens e na CI é SEMPRE um destes locks, com
# `pip install --require-hashes`:
#
#   requirements/dev.txt      CI e desenvolvimento: base + extras dev e gateway
#   requirements/app.txt      imagem `app` (api, worker, scheduler): só a base
#   requirements/gateway.txt  imagem `gateway`: base + extra gateway
#   requirements/build.txt    backend de build (hatchling), para instalar o projeto com
#                             --no-build-isolation sem descarregar nada sem hash
#
# Python 3.12, resolução universal (os mesmos locks servem para Linux e para o Windows de dev).
# app e gateway são resolvidos com as versões do dev como restrições: os testes da CI correm
# exatamente com as versões que vão para as imagens.
#
# Uso (a partir da raiz do repositório; só precisa de Docker):
#   back/requirements/atualizar.sh              # acrescenta/remove o que mudou no pyproject,
#                                               # mantendo as versões já fixadas
#   back/requirements/atualizar.sh --upgrade    # sobe tudo para as versões mais recentes
#   back/requirements/atualizar.sh --upgrade-package cryptography
# Depois: correr os testes, o pip-audit (`pip-audit -r back/requirements/app.txt`) e o Trivy
# (workflow `seguranca`), e fazer commit dos 4 ficheiros juntos.
set -euo pipefail
export MSYS_NO_PATHCONV=1
UV_IMAGEM="ghcr.io/astral-sh/uv:0.13.12-python3.12-trixie-slim@sha256:e887a80d56c5de4f852a9e3af036fb659f5bdf8d630f78bbd946ebcaa56719e0"
BACK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"

docker run --rm -v "$BACK:/back" -w /back -e UV_NO_CACHE=1 "$UV_IMAGEM" sh -euc '
    comum="--universal --python-version 3.12 --generate-hashes --quiet
           --custom-compile-command back/requirements/atualizar.sh $*"
    uv pip compile pyproject.toml --extra dev --extra gateway $comum -o requirements/dev.txt
    # Restrições sem hashes, tiradas do dev.txt (pacote==versão ; marcadores).
    grep -E "^[A-Za-z0-9]" requirements/dev.txt | sed "s/ *\\\\$//" > /tmp/restricoes.txt
    uv pip compile pyproject.toml -c /tmp/restricoes.txt $comum -o requirements/app.txt
    uv pip compile pyproject.toml --extra gateway -c /tmp/restricoes.txt $comum \
        -o requirements/gateway.txt
    # editables: pedido pelo hatchling para `pip install -e .` (CI e dev), não pelo projeto.
    printf "hatchling>=1.25\neditables\n" > /tmp/build.in
    uv pip compile /tmp/build.in -c /tmp/restricoes.txt $comum -o requirements/build.txt
' sh "$@"
echo "locks atualizados em back/requirements/"
