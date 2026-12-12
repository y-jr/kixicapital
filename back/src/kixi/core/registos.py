"""Logs estruturados (RNF-14): uma linha JSON por registo, com o id de correlação.

`FiltroContexto` junta a cada registo o `id_correlacao` do contexto (gerado no servidor, o
mesmo da auditoria e do `X-Request-ID` da resposta) e o `id_correlacao_cliente` (o
`X-Request-ID` que o cliente enviou, se válido). O do cliente só existe aqui: nunca vai para
a auditoria (`core/contexto.py`).

`configurar_registos()` liga um handler JSON (stderr) ao logger `kixi`; a API chama-o em
`create_app`. O Alloy lê o stdout/stderr dos contentores e envia para o Loki
(`infra/observabilidade`). Nada de dados pessoais nas mensagens nem nos `extra` (RNF-13).
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from kixi.core.contexto import contexto_atual

_LOGGER_RAIZ = "kixi"
# Atributos de um LogRecord vazio: o que sobra no registo são os `extra` do chamador.
_PADRAO = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class FiltroContexto(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        contexto = contexto_atual()
        record.id_correlacao = contexto.id_correlacao if contexto else None
        record.id_correlacao_cliente = contexto.id_correlacao_cliente if contexto else None
        return True


# Chaves da linha que os `extra` nunca substituem.
_BASE = frozenset(
    {"em", "nivel", "logger", "mensagem", "excecao", "id_correlacao", "id_correlacao_cliente"}
)
# Partes (separadas por "_") de nomes de `extra` que podem trazer dados pessoais ou segredos
# (RNF-13): o valor sai "[omitido]". `codigo` apanha `codigo_*` (OTP, TOTP).
_PROIBIDAS = frozenset(
    {
        "bi",
        "nif",
        "conta",
        "numero",
        "telefone",
        "email",
        "senha",
        "token",
        "segredo",
        "otp",
        "codigo",
    }
)
_OMITIDO = "[omitido]"
_MAX_EXTRAS = 20
_MAX_VALOR = 256  # caracteres por valor de `extra` (e por item de uma lista)
_MAX_ITENS = 20
_MAX_MENSAGEM = 2_000
_MAX_EXCECAO = 4_000
# Bem abaixo dos 16 KB por linha (journald, json-file do Docker): a linha nunca passa daqui.
MAX_LINHA_BYTES = 12_000


def _truncar(texto: str, maximo: int) -> str:
    return texto if len(texto) <= maximo else texto[:maximo] + "…[truncado]"


def _proibida(chave: str) -> bool:
    nome = chave.lower()
    return "palavra_passe" in nome or any(p in _PROIBIDAS for p in nome.split("_"))


def _simples(valor: object) -> object:
    """str/int/float/bool/None; outro tipo vira o nome do tipo (nada de repr de objetos)."""
    if valor is None or isinstance(valor, bool | int | float):
        return valor
    if isinstance(valor, str):
        return _truncar(valor, _MAX_VALOR)
    return type(valor).__name__


def _valor_extra(valor: object) -> object:
    if isinstance(valor, list | tuple):
        itens = [_simples(v) for v in valor[:_MAX_ITENS]]
        return [*itens, "…[truncado]"] if len(valor) > _MAX_ITENS else itens
    return _simples(valor)


class FormatadorJson(logging.Formatter):
    """Uma linha JSON. Os `extra` do chamador entram depois das chaves base (que não podem
    substituir), só com tipos simples, sem chaves com dados pessoais e com tamanho limitado."""

    def format(self, record: logging.LogRecord) -> str:
        linha: dict[str, Any] = {
            "em": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "nivel": record.levelname,
            "logger": record.name,
            "mensagem": _truncar(record.getMessage(), _MAX_MENSAGEM),
            "id_correlacao": _simples(getattr(record, "id_correlacao", None)),
            "id_correlacao_cliente": _simples(getattr(record, "id_correlacao_cliente", None)),
        }
        extras = {
            chave: _OMITIDO if _proibida(chave) else _valor_extra(valor)
            for chave, valor in record.__dict__.items()
            if chave not in _PADRAO and chave not in _BASE and not chave.startswith("_")
        }
        for chave in list(extras)[:_MAX_EXTRAS]:
            linha[_truncar(chave, 64)] = extras[chave]
        if record.exc_info:
            linha["excecao"] = _truncar(self.formatException(record.exc_info), _MAX_EXCECAO)
        texto = json.dumps(linha, ensure_ascii=False)
        if len(texto.encode()) > MAX_LINHA_BYTES:
            # Último recurso (ex.: muitos caracteres multibyte): só a base, mais curta.
            base = {k: linha[k] for k in ("em", "nivel", "logger") if k in linha}
            base["mensagem"] = _truncar(linha["mensagem"], 500)
            base["id_correlacao"] = linha["id_correlacao"]
            base["id_correlacao_cliente"] = linha["id_correlacao_cliente"]
            if "excecao" in linha:
                base["excecao"] = _truncar(linha["excecao"], 1_000)
            base["truncado"] = True
            texto = json.dumps(base, ensure_ascii=False)
        return texto


class _SaidaErro(logging.StreamHandler):  # type: ignore[type-arg]
    """Escreve no `sys.stderr` do momento (como o `logging.lastResort`), não no da criação."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self) -> Any:  # type: ignore[override]
        return sys.stderr


def configurar_registos(nivel: int = logging.INFO) -> None:
    """Idempotente: chamar mais de uma vez não duplica linhas."""
    logger = logging.getLogger(_LOGGER_RAIZ)
    if any(isinstance(h, _SaidaErro) for h in logger.handlers):
        return
    handler = _SaidaErro()
    handler.addFilter(FiltroContexto())
    handler.setFormatter(FormatadorJson())
    logger.addHandler(handler)
    logger.setLevel(nivel)
