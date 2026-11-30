"""Lógica do gateway sem Celery: envio idempotente e retornos para a fila (RF-LIQ-01/02, TC-10).

Usa um PGP falso (rápido e determinístico na verificação); o PGP real está em test_gateway_pgp e
no ciclo com o simulador (test_gateway_simulador).
"""

from __future__ import annotations

import contextlib
import logging
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from gateway_apoio import CHAVE_FILA, lote_exemplo, mensagem_lote
from kixi_bank_gateway.adaptadores import AdaptadorMemoria, ErroTransporte
from kixi_bank_gateway.arquivo import ArquivoMemoria
from kixi_bank_gateway.envelope import abrir, selar
from kixi_bank_gateway.formato import (
    CSV_V1,
    CodigoErro,
    FicheiroInvalido,
    Lote,
    RegistoInstrucao,
    RegistoRetorno,
    Retorno,
    sha256,
)
from kixi_bank_gateway.servico import (
    FILA_KIXI,
    TAREFA_IMPORTAR_RETORNO,
    TAREFA_REGISTAR_ENVIO,
    Contexto,
    LigacaoBanco,
    Ocupado,
    chave_recibo,
    recolher_retornos,
    tratar_enviar_lote,
)

FUSO = ZoneInfo("Africa/Luanda")
AGORA = datetime(2026, 12, 4, 6, 0, 3, tzinfo=FUSO)
LOTE = lote_exemplo()


class PgpFalso:
    """`FALSO|<assinante>|<destinatario>|<aleatorio>|<claro>`: não determinístico como o PGP."""

    def __init__(self, proprio: str) -> None:
        self.proprio = proprio

    def assinar_e_cifrar(self, conteudo: bytes, destinatario: str) -> bytes:
        cabeca = f"FALSO|{self.proprio}|{destinatario}|{secrets.token_hex(4)}|"
        return cabeca.encode() + conteudo

    def decifrar_e_verificar(self, conteudo: bytes, assinante: str) -> bytes:
        partes = conteudo.split(b"|", 4)
        if len(partes) != 5 or partes[0] != b"FALSO" or partes[2].decode() != self.proprio:
            raise FicheiroInvalido(CodigoErro.DECIFRAGEM_FALHOU)
        if partes[1].decode() != assinante:
            raise FicheiroInvalido(CodigoErro.ASSINATURA_INVALIDA)
        return partes[4]


@dataclass
class Montagem:
    ctx: Contexto
    arquivo: ArquivoMemoria
    adaptador: AdaptadorMemoria
    enviadas: list[tuple[str, list[Any], str]] = field(default_factory=list)

    def mensagens(self, tarefa: str, aad: str, id_: str | None = None) -> list[dict[str, Any]]:
        assert all(fila == FILA_KIXI for _, _, fila in self.enviadas)
        return [
            abrir(CHAVE_FILA, aad, args[0], id_)
            for nome, args, _ in self.enviadas
            if nome == tarefa
        ]


@pytest.fixture
def m() -> Montagem:
    arquivo = ArquivoMemoria()
    adaptador = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = Contexto(
        chave_fila=CHAVE_FILA,
        arquivo=arquivo,
        pgp=PgpFalso("KIXI"),
        bancos={"BAI": LigacaoBanco("BAI", CSV_V1, "BANCO", lambda: adaptador)},
        enviar_tarefa=lambda nome, args, fila: enviadas.append((nome, args, fila)),
        relogio=lambda: AGORA,
    )
    return Montagem(ctx, arquivo, adaptador, enviadas)


def _pedido(lote: Lote = LOTE, **alteracoes: Any) -> dict[str, Any]:
    return selar(CHAVE_FILA, "enviar_lote", lote.lote_id, {**mensagem_lote(lote), **alteracoes})


# --- gateway.enviar_lote --------------------------------------------------------------------------


def test_envio_gera_arquiva_envia_e_responde(m: Montagem) -> None:
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    nome = f"KIXI_BAI_contribuicoes_20261204_{LOTE.lote_id}.csv.pgp"
    caminho = f"envio/BAI/2026/12/{nome}"

    assert list(m.adaptador.enviados) == [nome]
    enviado = m.adaptador.enviados[nome]
    assert m.arquivo.objetos[caminho] == enviado  # tal como foi enviado
    assert m.arquivo.retencao[caminho].year >= datetime.now().year + 10  # RF-BAN-04
    # Cifrado para o banco e assinado pela Kixi; em claro é o CSV v1 do lote.
    claro = PgpFalso("BANCO").decifrar_e_verificar(enviado, "KIXI")
    assert CSV_V1.ler_lote(claro, "BAI") == LOTE

    [resposta] = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert (
        resposta
        == resultado
        == {
            "lote_id": LOTE.lote_id,
            "banco": "BAI",
            "ok": True,
            "erro": None,
            "nome": nome,
            "sha256": sha256(enviado),
            "caminho_objeto": caminho,
            "enviado_em": "2026-12-04T06:00:03+01:00",
        }
    )
    assert m.enviadas[0][2] == "kixi"


def test_reenvio_do_mesmo_lote_e_idempotente(m: Montagem) -> None:
    primeiro = tratar_enviar_lote(m.ctx, _pedido())
    objetos = dict(m.arquivo.objetos)
    segundo = tratar_enviar_lote(m.ctx, _pedido())

    assert segundo == primeiro
    assert m.adaptador.envios_feitos == 1  # nenhum ficheiro novo
    assert m.arquivo.objetos == objetos
    respostas = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert len(respostas) == 2 and respostas[0]["sha256"] == respostas[1]["sha256"]


def test_reenvio_com_conteudo_diferente_devolve_o_primeiro(
    m: Montagem, caplog: pytest.LogCaptureFixture
) -> None:
    primeiro = tratar_enviar_lote(m.ctx, _pedido())
    outro = replace(LOTE, registos=LOTE.registos[:1])
    with caplog.at_level(logging.WARNING):
        assert tratar_enviar_lote(m.ctx, _pedido(outro)) == primeiro
    assert "reenvio_com_conteudo_diferente" in caplog.messages
    assert m.adaptador.envios_feitos == 1


def test_falha_transitoria_repete_com_o_mesmo_ficheiro(m: Montagem) -> None:
    m.adaptador.falhar_envio = ErroTransporte("ligacao_falhou")
    with pytest.raises(ErroTransporte):
        tratar_enviar_lote(m.ctx, _pedido(), ultima_tentativa=False)
    assert m.enviadas == []  # a tarefa repete; ainda não responde
    arquivado = dict(m.arquivo.objetos)
    assert len(arquivado) == 1  # o ficheiro já ficou no arquivo, sem recibo

    m.adaptador.falhar_envio = None
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    assert resultado is not None and resultado["ok"]
    assert resultado["sha256"] == sha256(next(iter(arquivado.values())))  # o mesmo ficheiro


def test_falha_na_ultima_tentativa_responde_ok_false(m: Montagem) -> None:
    m.adaptador.falhar_envio = ErroTransporte("ligacao_falhou")
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    assert resultado is not None
    assert (resultado["ok"], resultado["erro"], resultado["enviado_em"]) == (
        False,
        "ligacao_falhou",
        None,
    )
    assert m.arquivo.ler(chave_recibo(LOTE.lote_id)) is None  # um reenvio volta a tentar
    [resposta] = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio")
    assert resposta == resultado

    m.adaptador.falhar_envio = None
    novo = tratar_enviar_lote(m.ctx, _pedido())
    assert novo is not None and novo["ok"] and novo["sha256"] == resultado["sha256"]


@pytest.mark.parametrize(
    ("alteracoes", "erro"),
    [
        (
            {"registos": [{"referencia": "kx-1", "tipo": "debito", "conta": "0040", "valor": 1}]},
            "referencia_invalida",
        ),
        (
            {"registos": [{"referencia": "KX1", "tipo": "debito", "conta": "0040", "valor": True}]},
            "valor_invalido",
        ),
        (
            {"registos": [{"referencia": "KX1", "tipo": "debito", "conta": "0040", "valor": "1"}]},
            "valor_invalido",
        ),
        (
            {"registos": [{"referencia": "KX1", "tipo": "debito", "conta": "0040"}]},
            "mensagem_invalida",
        ),
        ({"registos": []}, "sem_registos"),
        ({"tipo": "outro"}, "tipo_lote_invalido"),
        ({"data": "04/12/2026"}, "data_invalida"),
        ({"data": "2026-02-30"}, "data_invalida"),
        ({"banco": "BFA"}, "banco_desconhecido"),
    ],
)
def test_lote_invalido_responde_ok_false_sem_gerar_ficheiro(
    m: Montagem, alteracoes: dict[str, Any], erro: str
) -> None:
    resultado = tratar_enviar_lote(m.ctx, _pedido(**alteracoes))
    assert resultado is not None and (resultado["ok"], resultado["erro"]) == (False, erro)
    assert m.adaptador.enviados == {} and m.arquivo.objetos == {}
    [resposta] = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert resposta["erro"] == erro


def test_envelope_invalido_e_recusado_sem_resposta(
    m: Montagem, caplog: pytest.LogCaptureFixture
) -> None:
    copiado = selar(CHAVE_FILA, "registar_envio", LOTE.lote_id, mensagem_lote(LOTE))
    with caplog.at_level(logging.WARNING):
        assert tratar_enviar_lote(m.ctx, copiado) is None
    assert m.enviadas == [] and m.adaptador.enviados == {}
    assert "envelope_recusado" in caplog.messages
    assert "0040" not in caplog.text  # nada do conteúdo no log


def test_id_do_envelope_tem_de_ser_o_lote(m: Montagem) -> None:
    trocado = selar(CHAVE_FILA, "enviar_lote", "outro-lote", mensagem_lote(LOTE))
    assert tratar_enviar_lote(m.ctx, trocado) is None
    assert m.enviadas == []


def test_id_como_segundo_argumento(m: Montagem) -> None:
    envelope = _pedido()
    del envelope["id"]
    resultado = tratar_enviar_lote(m.ctx, envelope, LOTE.lote_id)
    assert resultado is not None and resultado["ok"]


def test_lote_ocupado_por_outro_processo(m: Montagem) -> None:
    @contextlib.contextmanager
    def ocupado(_nome: str) -> Iterator[bool]:
        yield False

    m.ctx.trinco = ocupado
    with pytest.raises(Ocupado):
        tratar_enviar_lote(m.ctx, _pedido())
    assert m.adaptador.enviados == {}


# --- gateway.recolher_retornos --------------------------------------------------------------------


def _ficheiro_retorno(
    *, assinante: str = "BANCO", total: int | None = None, recusar: tuple[str, ...] = ()
) -> bytes:
    retorno = Retorno(
        LOTE.lote_id,
        "BAI",
        LOTE.tipo,
        LOTE.data,
        tuple(
            RegistoRetorno(r.referencia, "recusado", r.valor, "SALDO")
            if r.referencia in recusar
            else RegistoRetorno(r.referencia, "executado", r.valor)
            for r in LOTE.registos
        ),
    )
    claro = CSV_V1.gerar_retorno(retorno)
    if total is not None:
        claro = claro.replace(f"total={retorno.total}".encode(), f"total={total}".encode(), 1)
    return PgpFalso(assinante).assinar_e_cifrar(claro, "KIXI")


def test_retorno_valido_vai_para_a_fila_com_o_envelope_certo(m: Montagem) -> None:
    nome = f"RET_KIXI_BAI_contribuicoes_20261204_{LOTE.lote_id}.csv.pgp"
    conteudo = _ficheiro_retorno(recusar=("KXAB12C4",))
    m.adaptador.colocar_retorno(nome, conteudo)

    recolher_retornos(m.ctx, "BAI")

    [(tarefa, args, fila)] = m.enviadas
    assert (tarefa, fila) == (TAREFA_IMPORTAR_RETORNO, "kixi")
    resumo = sha256(conteudo)
    assert args[0]["id"] == resumo  # AAD importar_retorno|<sha256>
    mensagem = abrir(CHAVE_FILA, "importar_retorno", args[0], resumo)
    assert mensagem == {
        "banco": "BAI",
        "nome": nome,
        "sha256": resumo,
        "caminho_objeto": f"retorno/BAI/2026/12/{nome}",
        "recebido_em": "2026-12-04T06:00:03+01:00",
        "valido": True,
        "erro": None,
        "lote_id": LOTE.lote_id,
        "registos": [
            {"referencia": "KXAB12C3", "estado": "executado", "valor": 25_000_000, "motivo": ""},
            {
                "referencia": "KXAB12C4",
                "estado": "recusado",
                "valor": 25_000_000,
                "motivo": "SALDO",
            },
            {"referencia": "KXAB12C5", "estado": "executado", "valor": 10_000_000, "motivo": ""},
        ],
    }
    assert m.arquivo.objetos[mensagem["caminho_objeto"]] == conteudo  # tal como chegou
    assert nome in m.adaptador.processados and m.adaptador.retornos == {}

    recolher_retornos(m.ctx, "BAI")  # não volta a trazer o mesmo ficheiro
    assert len(m.enviadas) == 1


@pytest.mark.parametrize(
    ("conteudo", "erro", "lote_id"),
    [
        (_ficheiro_retorno(assinante="INTRUSO"), "assinatura_invalida", None),
        (b"ficheiro em claro, sem PGP", "decifragem_falhou", None),
        (_ficheiro_retorno(total=1), "total_divergente", LOTE.lote_id),
    ],
    ids=["assinatura", "sem-pgp", "total"],
)
def test_tc10_retorno_invalido_e_arquivado_e_publicado_como_invalido(
    m: Montagem, conteudo: bytes, erro: str, lote_id: str | None
) -> None:
    m.adaptador.colocar_retorno("RET_1.csv.pgp", conteudo)
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert (mensagem["valido"], mensagem["erro"], mensagem["registos"]) == (False, erro, [])
    assert mensagem["lote_id"] == lote_id
    assert m.arquivo.objetos["retorno/BAI/2026/12/RET_1.csv.pgp"] == conteudo  # arquivado
    [publicada] = m.mensagens(TAREFA_IMPORTAR_RETORNO, "importar_retorno")
    assert publicada == mensagem
    assert "RET_1.csv.pgp" in m.adaptador.processados


def test_mesmo_nome_com_outro_conteudo_e_arquivado_ao_lado(m: Montagem) -> None:
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    recolher_retornos(m.ctx, "BAI")
    segundo = _ficheiro_retorno(recusar=("KXAB12C3",))
    m.adaptador.colocar_retorno("RET_1.csv.pgp", segundo)
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert mensagem["caminho_objeto"] == (
        f"retorno/BAI/2026/12/{sha256(segundo)[:16]}_RET_1.csv.pgp"
    )
    assert len(m.arquivo.objetos) == 2


def test_falha_ao_publicar_deixa_o_ficheiro_para_a_proxima(m: Montagem) -> None:
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())

    def falha(*_: object) -> None:
        raise ConnectionError("redis em baixo")

    enviar = m.ctx.enviar_tarefa
    m.ctx.enviar_tarefa = falha
    with pytest.raises(ConnectionError):
        recolher_retornos(m.ctx, "BAI")
    assert "RET_1.csv.pgp" in m.adaptador.retornos  # não foi marcado
    assert len(m.arquivo.objetos) == 1  # mas já está arquivado

    m.ctx.enviar_tarefa = enviar
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert mensagem["valido"] and len(m.arquivo.objetos) == 1  # o mesmo objeto, sem duplicar


def test_retorno_demasiado_grande_fica_no_servidor(m: Montagem) -> None:
    m.adaptador.tamanho_max = 10
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    assert recolher_retornos(m.ctx, "BAI") == []
    assert m.enviadas == [] and "RET_1.csv.pgp" in m.adaptador.retornos


def test_recolha_ocupada_nao_faz_nada(m: Montagem) -> None:
    @contextlib.contextmanager
    def ocupado(_nome: str) -> Iterator[bool]:
        yield False

    m.ctx.trinco = ocupado
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    assert recolher_retornos(m.ctx, "BAI") == []
    assert "RET_1.csv.pgp" in m.adaptador.retornos


def test_banco_nao_configurado(m: Montagem) -> None:
    with pytest.raises(ValueError):
        recolher_retornos(m.ctx, "BFA")


def test_envio_e_retorno_do_mesmo_mes_ficam_em_pastas_separadas(m: Montagem) -> None:
    tratar_enviar_lote(m.ctx, _pedido())
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    recolher_retornos(m.ctx, "BAI")
    prefixos = {k.split("/", 1)[0] for k in m.arquivo.objetos}
    assert prefixos == {"envio", "retorno", "recibos"}


def test_ano_e_mes_do_arquivo_vem_da_data_do_lote(m: Montagem) -> None:
    lote = replace(
        LOTE,
        data=date(2027, 1, 25),
        registos=(RegistoInstrucao("KXJAN1", "credito", "0040", 148_500_000),),
    )
    m.ctx.relogio = lambda: AGORA + timedelta(days=52)
    resultado = tratar_enviar_lote(m.ctx, _pedido(lote))
    assert resultado is not None
    assert resultado["caminho_objeto"].startswith("envio/BAI/2027/01/KIXI_BAI_contribuicoes_")
