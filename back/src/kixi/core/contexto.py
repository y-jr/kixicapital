"""Contexto do pedido: quem, de onde e com que id de correlação (RF-BKO-06, RNF-14).

O middleware abre um contexto por pedido HTTP; a autenticação preenche o ator; a sessão de
BD (`core/db.py`) passa-o aos triggers de auditoria. Os jobs abrem o seu próprio contexto
com `em_contexto("job:<nome>")`.

O ator é sempre um identificador (`<papel>:<id>`), nunca nome, e-mail ou telefone (RNF-13).
"""

import ipaddress
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kixi.core.ids import uuid7

ATOR_ANONIMO = "anonimo"
CABECALHO_CORRELACAO = "x-request-id"
_ID_CORRELACAO_VALIDO = re.compile(r"[A-Za-z0-9._-]{8,64}")


@dataclass(slots=True)
class Contexto:
    ator: str
    ip: str | None
    id_correlacao: str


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


@contextmanager
def em_contexto(
    ator: str, ip: str | None = None, id_correlacao: str | None = None
) -> Iterator[Contexto]:
    contexto = Contexto(ator, _ip_valido(ip), id_correlacao or str(uuid7()))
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
        recebido_txt = recebido.decode("latin-1")
        id_correlacao = (
            recebido_txt if _ID_CORRELACAO_VALIDO.fullmatch(recebido_txt) else str(uuid7())
        )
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

        with em_contexto(ATOR_ANONIMO, cliente[0] if cliente else None, id_correlacao):
            await self.app(scope, receive, enviar)
