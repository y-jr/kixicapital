"""Contexto do pedido: quem, de onde e com que id de correlação (RF-BKO-06, RNF-14).

O middleware abre um contexto por pedido HTTP; a autenticação preenche o ator; a sessão de
BD (`core/db.py`) passa-o aos triggers de auditoria. Os jobs abrem o seu próprio contexto
com `em_contexto("job:<nome>")`.

O ator é sempre um identificador (`<papel>:<id>`), nunca nome, e-mail ou telefone (RNF-13).

O id de correlação é SEMPRE gerado no servidor (UUIDv7): é o que vai para a auditoria, para
os logs e para o `X-Request-ID` da resposta. Um `X-Request-ID` enviado pelo cliente, se for
válido, fica à parte em `id_correlacao_cliente` e só vai para os logs (`core/registos.py`):
assim um cliente não consegue forjar nem fazer colidir ids de correlação na auditoria.
"""

import ipaddress
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kixi.core.ids import uuid7

_log = logging.getLogger("kixi.pedidos")

ATOR_ANONIMO = "anonimo"
CABECALHO_CORRELACAO = "x-request-id"
_ID_CORRELACAO_VALIDO = re.compile(r"[A-Za-z0-9._-]{8,64}")


@dataclass(slots=True)
class Contexto:
    ator: str
    ip: str | None
    id_correlacao: str  # gerado no servidor: auditoria, logs, resposta
    id_correlacao_cliente: str | None = None  # o X-Request-ID do cliente: só logs


_contexto: ContextVar[Contexto | None] = ContextVar("kixi_contexto", default=None)


def contexto_atual() -> Contexto | None:
    return _contexto.get()


def _ip_valido(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None  # ex.: "testclient"; a coluna é INET


def id_correlacao_cliente_valido(recebido: str | None) -> str | None:
    """O `X-Request-ID` do cliente, se tiver o formato aceite; senão, nada."""
    if recebido and _ID_CORRELACAO_VALIDO.fullmatch(recebido):
        return recebido
    return None


@contextmanager
def em_contexto(
    ator: str,
    ip: str | None = None,
    id_correlacao: str | None = None,
    id_correlacao_cliente: str | None = None,
) -> Iterator[Contexto]:
    """`id_correlacao` é para quem já tem um id gerado no servidor (ex.: testes); omitido,
    gera-se um UUIDv7. Nunca passar aqui um valor vindo do cliente: esse vai em
    `id_correlacao_cliente`."""
    contexto = Contexto(
        ator,
        _ip_valido(ip),
        id_correlacao or str(uuid7()),
        id_correlacao_cliente_valido(id_correlacao_cliente),
    )
    token = _contexto.set(contexto)
    try:
        yield contexto
    finally:
        _contexto.reset(token)


def definir_ator(ator: str) -> None:
    """Chamado pela autenticação. O objeto é partilhado, por isso a alteração chega ao
    endpoint mesmo quando corre noutra thread (contexto copiado)."""
    contexto = _contexto.get()
    if contexto is not None:
        contexto.ator = ator


class MiddlewareContexto:
    """ASGI puro (sem BaseHTTPMiddleware, para o ContextVar chegar ao endpoint).

    O IP vem de `scope["client"]`. Atrás de um proxy na VPS, o Uvicorn tem de correr com
    `--proxy-headers --forwarded-allow-ips=<ip do proxy>`; nunca confiar no
    X-Forwarded-For vindo diretamente do cliente.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        recebido = dict(scope["headers"]).get(CABECALHO_CORRELACAO.encode(), b"")
        # Sempre gerado aqui; o do cliente, se válido, fica à parte (só para os logs).
        id_correlacao = str(uuid7())
        id_cliente = id_correlacao_cliente_valido(recebido.decode("latin-1"))
        cliente = scope.get("client")

        async def enviar(mensagem: Message) -> None:
            if mensagem["type"] == "http.response.start":
                cabecalhos = list(mensagem.get("headers", []))
                cabecalhos.append((CABECALHO_CORRELACAO.encode(), id_correlacao.encode()))
                # ASVS 8.2.1: respostas da API não ficam na cache do browser (BI, NIF, conta
                # no portal web), salvo as que o dizem explicitamente (ex.: /bancos).
                if not any(nome.lower() == b"cache-control" for nome, _ in cabecalhos):
                    cabecalhos.append((b"cache-control", b"no-store"))
                mensagem["headers"] = cabecalhos
            await send(mensagem)

        with em_contexto(ATOR_ANONIMO, cliente[0] if cliente else None, id_correlacao, id_cliente):
            if id_cliente is not None:
                # Liga os dois ids nos logs, mesmo que o pedido não registe mais nada.
                _log.debug("id de correlação do cliente recebido")
            await self.app(scope, receive, enviar)
