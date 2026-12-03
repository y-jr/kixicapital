"""Logs estruturados (RNF-13, RNF-14): o `FormatadorJson` não deixa sair dados pessoais nem
linhas enormes, e os `extra` não substituem as chaves base (revisão de segurança pós-S6, B7)."""

import json
import logging
import sys
from typing import Any

import pytest

from kixi.core.contexto import em_contexto
from kixi.core.registos import MAX_LINHA_BYTES, FiltroContexto, FormatadorJson


def _linha(msg: str = "m", exc: bool = False, **extra: Any) -> dict[str, Any]:
    registo = logging.makeLogRecord({"name": "kixi.teste", "levelname": "INFO", "msg": msg})
    for chave, valor in extra.items():
        setattr(registo, chave, valor)
    if exc:
        try:
            raise RuntimeError("x" * 50_000)
        except RuntimeError:
            registo.exc_info = sys.exc_info()
    with em_contexto("job:teste", id_correlacao="servidor-0001"):
        FiltroContexto().filter(registo)
    texto = FormatadorJson().format(registo)
    assert len(texto.encode()) <= MAX_LINHA_BYTES
    resultado: dict[str, Any] = json.loads(texto)
    return resultado


def test_extras_nao_substituem_as_chaves_base() -> None:
    linha = _linha(
        "verdadeira",
        em="1970",
        nivel="CRITICAL",
        logger="outro",
        mensagem="falsa",
        excecao="forjada",
    )
    assert linha["mensagem"] == "verdadeira"
    assert linha["nivel"] == "INFO" and linha["logger"] == "kixi.teste"
    assert linha["em"] != "1970"
    assert "excecao" not in linha


def test_extra_nao_forja_o_id_de_correlacao() -> None:
    # O filtro escreve os ids do contexto por cima do que o chamador pôs.
    linha = _linha(id_correlacao="forjado", id_correlacao_cliente="forjado")
    assert linha["id_correlacao"] == "servidor-0001"
    assert linha["id_correlacao_cliente"] is None


@pytest.mark.parametrize(
    "chave",
    [
        "bi",
        "nif",
        "conta",
        "numero",
        "numero_conta",
        "telefone",
        "email",
        "palavra_passe",
        "senha",
        "token",
        "segredo",
        "otp",
        "codigo",
        "codigo_otp",
        "email_destino",
        "Token_Push",
    ],
)
def test_chaves_proibidas_saem_omitidas(chave: str) -> None:
    linha = _linha(**{chave: "004718263LA041"})
    assert linha[chave] == "[omitido]"
    assert "004718263LA041" not in json.dumps(linha)


def test_chaves_permitidas_passam() -> None:
    linha = _linha(notificacao_id="n-1", canal="sms", estado="enviada", tentativas=2, ok=True)
    assert linha["notificacao_id"] == "n-1" and linha["canal"] == "sms"
    assert linha["tentativas"] == 2 and linha["ok"] is True


def test_so_tipos_simples() -> None:
    class Utilizador:
        def __repr__(self) -> str:
            return "Utilizador(bi=004718263LA041)"

    linha = _linha(
        quem=Utilizador(),
        mapa={"bi": "004718263LA041"},
        bytes_=b"segredo",
        lista=[1, "a", None, Utilizador()],
        real=1.5,
    )
    assert linha["quem"] == "Utilizador"
    assert linha["mapa"] == "dict"
    assert linha["bytes_"] == "bytes"
    assert linha["lista"] == [1, "a", None, "Utilizador"]
    assert linha["real"] == 1.5
    assert "004718263LA041" not in json.dumps(linha)


def test_valores_e_listas_longos_sao_truncados() -> None:
    linha = _linha(texto="y" * 10_000, lista=list(range(100)))
    assert len(linha["texto"]) < 300 and linha["texto"].endswith("[truncado]")
    assert len(linha["lista"]) == 21 and linha["lista"][-1] == "…[truncado]"


def test_mensagem_e_excecao_enormes_ficam_abaixo_do_limite() -> None:
    linha = _linha("z" * 100_000, exc=True)
    assert linha["mensagem"].endswith("[truncado]")
    assert linha["excecao"].endswith("[truncado]")


def test_linha_multibyte_cai_para_a_base() -> None:
    # 2000 caracteres de 4 bytes e muitos extras: passa o limite e fica só a base.
    extras = {f"campo{i}": "😀" * 256 for i in range(20)}
    linha = _linha("😀" * 5_000, exc=True, **extras)
    assert linha["truncado"] is True
    assert "campo0" not in linha
    assert linha["id_correlacao"] == "servidor-0001"


def test_numero_de_extras_limitado() -> None:
    linha = _linha(**{f"c{i}": i for i in range(50)})
    assert sum(1 for k in linha if k.startswith("c") and k[1:].isdigit()) == 20
