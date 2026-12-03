"""Refresh token das apps web num cookie `HttpOnly` (ASVS V3; pendente da secção 6 do contexto,
endurecido com a revisão de segurança pós-S6: A1, M1).

Só camada HTTP (usada pela `api.py` da identidade). Contrato com o cliente:

- a app web envia `X-Kixi-Cliente: web` nos pedidos de `/auth/*` que emitem, renovam ou
  terminam sessão; sem o cabeçalho (app móvel) tudo fica como antes (token no JSON);
- com o cabeçalho, o JSON traz `refresh_token: null` e o token vai em
  `Set-Cookie: __Host-kixi_refresh=...; HttpOnly; Secure; SameSite=Strict; Path=/;
  Max-Age=<o que falta da sessão>`; `/auth/refresh` e `/auth/sair` leem-no do cookie (são
  os únicos que o leem, apesar de o `Path=/` o levar a toda a API).

As três apps (participante, portal do banco, backoffice) são subdomínios do mesmo site, por
isso `SameSite=Strict` não as separa (A1). Em modo web:

- o `Origin` é obrigatório e tem de ser uma das três apps (`url_app`, `url_portal_banco`,
  `url_backoffice`) e a própria origem do pedido (esquema e host como o Caddy os encaminha;
  o Uvicorn só confia no `X-Forwarded-Proto` do proxy, `--forwarded-allow-ips`). Em dev,
  as apps em localhost chamam a API noutra porta e basta estarem em `cors_origens`;
- `Sec-Fetch-Site`, quando vem, tem de ser `same-origin` (em dev também `same-site`);
- cada app só abre, renova ou termina sessões dos seus papéis (`PAPEIS_POR_APP`): o
  cookie de uma app não serve noutra, nem um operador entra pela app do participante.

O prefixo `__Host-` (M1) impede que um subdomínio irmão defina o cookie com
`Domain=kixicapital.ao` (cookie tossing); se mesmo assim chegarem dois, recusa-se (401).
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import Request, Response

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.core.security import Papel

CABECALHO_CLIENTE = "X-Kixi-Cliente"
CLIENTE_WEB = "web"
COOKIE_REFRESH = "__Host-kixi_refresh"
COOKIE_REFRESH_DEV = "kixi_refresh"  # só com KIXI_COOKIE_REFRESH_SEGURO=false (dev)

# Que papéis entram por cada app web (a confirmar com a equipa Kixi e os bancos).
PAPEIS_POR_APP: Mapping[str, frozenset[Papel]] = {
    "app": frozenset({Papel.PARTICIPANTE}),
    "banco": frozenset({Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR}),
    "backoffice": frozenset({Papel.KIXI_OPERADOR, Papel.KIXI_FINANCEIRO, Papel.KIXI_COMPLIANCE}),
}


def e_cliente_web(valor: str | None) -> bool:
    return (valor or "").strip().lower() == CLIENTE_WEB


def _origem(url: str) -> str:
    """`esquema://host[:porta]` em minúsculas, sem caminho (`""` se não for um URL)."""
    partes = urlsplit(url.strip())
    if not partes.scheme or not partes.netloc:
        return ""
    return f"{partes.scheme}://{partes.netloc}".lower()


def _apps() -> dict[str, str]:
    """Origem de cada app web -> nome da app em `PAPEIS_POR_APP`."""
    s = get_settings()
    return {
        _origem(s.url_app): "app",
        _origem(s.url_portal_banco): "banco",
        _origem(s.url_backoffice): "backoffice",
    }


def _recusar(detalhe: str) -> ErroNegocio:
    return ErroNegocio("origem_invalida", detalhe, status=403)


def papeis_da_origem(request: Request) -> frozenset[Papel]:
    """Verifica a origem de um pedido em modo web (A1) e devolve os papéis que essa app
    pode usar. 403 `origem_invalida` se faltar o `Origin`, se não for uma das apps, se não
    for a própria origem do pedido (fora de dev) ou se `Sec-Fetch-Site` não bater certo."""
    s = get_settings()
    dev = s.ambiente == "dev"
    origem_bruta = request.headers.get("origin")
    if not origem_bruta:
        raise _recusar("Falta o cabeçalho Origin.")
    origem = _origem(origem_bruta)
    sitio = request.headers.get("sec-fetch-site")
    if sitio is not None and sitio.lower() not in (
        {"same-origin", "same-site"} if dev else {"same-origin"}
    ):
        raise _recusar("Pedido de outro sítio.")
    app = _apps().get(origem) if origem else None
    if app is None:
        raise _recusar("Origem do pedido não autorizada.")
    propria = _origem(f"{request.url.scheme}://{request.url.netloc}")
    entre_portas_em_dev = dev and origem in {_origem(o) for o in s.cors_origens}
    if origem != propria and not entre_portas_em_dev:
        raise _recusar("Origem do pedido não autorizada.")
    return PAPEIS_POR_APP[app]


def nome_cookie() -> str:
    return COOKIE_REFRESH if get_settings().cookie_refresh_seguro else COOKIE_REFRESH_DEV


def _atributos(max_age: int) -> str:
    seguro = "; Secure" if get_settings().cookie_refresh_seguro else ""
    # `__Host-`: Secure, Path=/ e sem Domain (só este host).
    return f"HttpOnly{seguro}; SameSite=Strict; Path=/; Max-Age={max_age}"


def cabecalho_apagar() -> str:
    """O valor de `Set-Cookie` que apaga o cookie (para `/auth/sair` e sessões inválidas)."""
    return f'{nome_cookie()}=""; {_atributos(0)}'


def sessao_invalida() -> ErroNegocio:
    """401 que também apaga o cookie."""
    return ErroNegocio(
        "sessao_invalida",
        "Sessão inválida ou expirada.",
        status=401,
        cabecalhos={"set-cookie": cabecalho_apagar()},
    )


def ler_cookie(request: Request) -> str | None:
    """O refresh token do cookie, ou None. Lê o cabeçalho `Cookie` em bruto (o Starlette só
    guarda o último de nomes repetidos): mais de um `kixi_refresh`/`__Host-kixi_refresh` é
    sinal de cookie tossing por um subdomínio irmão (M1) e dá 401 (apagando o nosso)."""
    encontrados: list[tuple[str, str]] = []
    for cabecalho in request.headers.getlist("cookie"):
        for parte in cabecalho.split(";"):
            nome, _, valor = parte.strip().partition("=")
            if nome in (COOKIE_REFRESH, COOKIE_REFRESH_DEV):
                encontrados.append((nome, valor.strip().strip('"')))
    if len(encontrados) > 1:
        raise sessao_invalida()
    if not encontrados or encontrados[0][0] != nome_cookie():
        return None
    valor = encontrados[0][1]
    return valor if 20 <= len(valor) <= 200 else None


def definir_cookie(response: Response, refresh_token: str, sessao_expira_em: datetime) -> None:
    """`Max-Age` = o que falta do prazo absoluto da sessão (7 dias participantes, 12 h
    operadores), para o browser não guardar o cookie mais tempo do que a sessão vale."""
    restante = int((sessao_expira_em - datetime.now(UTC)).total_seconds())
    response.headers.append(
        "set-cookie", f"{nome_cookie()}={refresh_token}; {_atributos(max(restante, 0))}"
    )


def apagar_cookie(response: Response) -> None:
    response.headers.append("set-cookie", cabecalho_apagar())
