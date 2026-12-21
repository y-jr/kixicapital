"""Lógica do gateway sem Celery (contrato v1.1): envio com recibo terminal, retornos e extratos
para a fila, reprocessamento a partir do arquivo (RF-LIQ-01/02, TC-10, A1, A2, M1).

Usa um PGP falso (rápido); o PGP real está em test_gateway_pgp e test_gateway_simulador.
"""

from __future__ import annotations

import contextlib
import json
import logging
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from gateway_apoio import CHAVE_FILA, lote_exemplo, mensagem_lote
from kixi_bank_gateway.adaptadores import (
    AdaptadorMemoria,
    EnvioFalhado,
    EnvioIncerto,
    ErroTransporte,
)
from kixi_bank_gateway.arquivo import ArquivoMemoria, ErroArquivo
from kixi_bank_gateway.envelope import abrir, selar
from kixi_bank_gateway.formato import (
    CSV_V1,
    CodigoErro,
    Extrato,
    FicheiroInvalido,
    Lote,
    Movimento,
    RegistoInstrucao,
    RegistoRetorno,
    Retorno,
    sha256,
)
from kixi_bank_gateway.servico import (
    FILA_KIXI,
    TAREFA_IMPORTAR_EXTRATO,
    TAREFA_IMPORTAR_RETORNO,
    TAREFA_REGISTAR_ENVIO,
    Contexto,
    LigacaoBanco,
    Ocupado,
    chave_recibo,
    recolher_retornos,
    reprocessar,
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
            abrir(CHAVE_FILA, aad, args[0], id_, agora=AGORA)
            for nome, args, _ in self.enviadas
            if nome == tarefa
        ]

    def ficheiros(self, prefixo: str) -> dict[str, bytes]:
        return {k: v for k, v in self.arquivo.objetos.items() if k.startswith(prefixo)}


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


def _pedido(lote: Lote = LOTE, *, emitido: datetime = AGORA, **alteracoes: Any) -> dict[str, Any]:
    return selar(
        CHAVE_FILA,
        "enviar_lote",
        lote.lote_id,
        {**mensagem_lote(lote), **alteracoes},
        validade=timedelta(hours=2),
        agora=emitido,
    )


# --- gateway.enviar_lote --------------------------------------------------------------------------


def test_envio_gera_arquiva_envia_e_responde(m: Montagem) -> None:
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    nome = f"KIXI_BAI_contribuicoes_20261204_{LOTE.lote_id}.csv.pgp"
    caminho = f"envio/BAI/2026/12/{nome}"

    assert list(m.adaptador.enviados) == [nome]
    enviado = m.adaptador.enviados[nome]
    assert m.arquivo.objetos[caminho] == enviado  # tal como foi enviado
    assert m.arquivo.retencao[caminho].year >= datetime.now().year + 10  # RF-BAN-04
    claro = PgpFalso("BANCO").decifrar_e_verificar(enviado, "KIXI")
    assert CSV_V1.ler_lote(claro, "BAI") == LOTE

    [resposta] = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert (
        resposta
        == resultado
        == {
            "lote_id": LOTE.lote_id,
            "banco": "BAI",
            "resultado": "enviado",
            "ok": True,
            "erro": None,
            "nome": nome,
            "sha256": sha256(enviado),
            "caminho_objeto": caminho,
            "enviado_em": "2026-12-04T06:00:03+01:00",
        }
    )


def test_mensagem_para_o_backend_expira_em_7_dias(m: Montagem) -> None:
    tratar_enviar_lote(m.ctx, _pedido())
    envelope = m.enviadas[0][1][0]
    assert envelope["kid"] == CHAVE_FILA.kid
    abrir(CHAVE_FILA, "registar_envio", envelope, agora=AGORA + timedelta(days=6, hours=23))
    with pytest.raises(Exception, match="expirada"):
        abrir(CHAVE_FILA, "registar_envio", envelope, agora=AGORA + timedelta(days=7, seconds=1))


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


def test_falha_confirmada_repete_com_o_mesmo_ficheiro(m: Montagem) -> None:
    m.adaptador.falhar_envio = EnvioFalhado("ligacao_falhou")
    with pytest.raises(EnvioFalhado):
        tratar_enviar_lote(m.ctx, _pedido(), ultima_tentativa=False)
    assert m.enviadas == []  # a tarefa repete; ainda não responde
    assert m.arquivo.ler(chave_recibo(LOTE.lote_id)) is None
    arquivado = m.ficheiros("envio/")
    assert len(arquivado) == 1  # o ficheiro já ficou no arquivo

    m.adaptador.falhar_envio = None
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    assert resultado is not None and resultado["resultado"] == "enviado"
    assert resultado["sha256"] == sha256(next(iter(arquivado.values())))  # o mesmo ficheiro


@pytest.mark.parametrize(
    ("falha", "esperado"),
    [
        (EnvioFalhado("rename_falhou"), "falhado"),
        (EnvioIncerto("estado_desconhecido"), "incerto"),
        (ErroTransporte("outra_coisa"), "incerto"),  # na dúvida, incerto
    ],
)
def test_a1_resultado_terminal_e_gravado_antes_de_publicar(
    m: Montagem, falha: ErroTransporte, esperado: str
) -> None:
    gravado_antes: list[bool] = []
    publicar = m.ctx.enviar_tarefa

    def ver_recibo(nome: str, args: list[Any], fila: str) -> None:
        gravado_antes.append(m.arquivo.ler(chave_recibo(LOTE.lote_id)) is not None)
        publicar(nome, args, fila)

    m.ctx.enviar_tarefa = ver_recibo
    m.adaptador.falhar_envio = falha
    resultado = tratar_enviar_lote(m.ctx, _pedido())
    assert resultado is not None
    assert (resultado["resultado"], resultado["ok"], resultado["enviado_em"]) == (
        esperado,
        False,
        None,
    )
    assert gravado_antes == [True]
    recibo = json.loads(m.arquivo.objetos[chave_recibo(LOTE.lote_id)])
    assert recibo["resultado"] == resultado


@pytest.mark.parametrize("falha", [EnvioFalhado("x"), EnvioIncerto("y")])
def test_a1_reentrega_com_recibo_terminal_nao_envia_nada(
    m: Montagem, falha: ErroTransporte
) -> None:
    m.adaptador.falhar_envio = falha
    primeiro = tratar_enviar_lote(m.ctx, _pedido())
    m.adaptador.falhar_envio = None  # o SFTP recuperou, mas o lote já tem resultado terminal

    segundo = tratar_enviar_lote(m.ctx, _pedido(emitido=AGORA - timedelta(minutes=30)))

    assert segundo == primeiro and segundo is not None and not segundo["ok"]
    assert m.adaptador.envios_feitos == 0 and m.adaptador.enviados == {}
    respostas = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert [r["resultado"] for r in respostas] == [primeiro["resultado"]] * 2


def test_a1_envio_incerto_nunca_se_repete(m: Montagem) -> None:
    m.adaptador.falhar_envio = EnvioIncerto("estado_desconhecido")
    resultado = tratar_enviar_lote(m.ctx, _pedido(), ultima_tentativa=False)
    assert resultado is not None and resultado["resultado"] == "incerto"


def test_a1_sem_recibo_gravado_nao_publica(m: Montagem) -> None:
    m.adaptador.falhar_envio = EnvioIncerto("estado_desconhecido")
    guardar = m.arquivo.guardar

    def falha_no_recibo(chave: str, conteudo: bytes, tipo: str = "") -> None:
        if chave.startswith("recibos/"):
            raise ErroArquivo("arquivo_indisponivel")
        guardar(chave, conteudo)

    m.arquivo.guardar = falha_no_recibo  # type: ignore[method-assign]
    with pytest.raises(ErroArquivo):
        tratar_enviar_lote(m.ctx, _pedido())
    assert m.enviadas == []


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
def test_lote_invalido_e_falhado_terminal_sem_gerar_ficheiro(
    m: Montagem, alteracoes: dict[str, Any], erro: str
) -> None:
    resultado = tratar_enviar_lote(m.ctx, _pedido(**alteracoes))
    assert resultado is not None
    assert (resultado["resultado"], resultado["ok"], resultado["erro"]) == ("falhado", False, erro)
    assert m.adaptador.enviados == {}
    assert set(m.arquivo.objetos) == {chave_recibo(LOTE.lote_id)}  # só o recibo
    [resposta] = m.mensagens(TAREFA_REGISTAR_ENVIO, "registar_envio", LOTE.lote_id)
    assert resposta["erro"] == erro


def test_envelope_invalido_e_recusado_sem_resposta(
    m: Montagem, caplog: pytest.LogCaptureFixture
) -> None:
    copiado = selar(CHAVE_FILA, "registar_envio", LOTE.lote_id, mensagem_lote(LOTE), agora=AGORA)
    with caplog.at_level(logging.WARNING):
        assert tratar_enviar_lote(m.ctx, copiado) is None
    assert m.enviadas == [] and m.adaptador.enviados == {}
    assert "envelope_recusado" in caplog.messages
    assert "0040" not in caplog.text  # nada do conteúdo no log


@pytest.mark.parametrize(
    "emitido",
    [AGORA - timedelta(hours=2, seconds=1), AGORA - timedelta(days=1), AGORA + timedelta(hours=1)],
    ids=["2h-e-1s", "um-dia", "no-futuro"],
)
def test_enviar_lote_expirado_ou_do_futuro_e_recusado(m: Montagem, emitido: datetime) -> None:
    assert tratar_enviar_lote(m.ctx, _pedido(emitido=emitido)) is None
    assert m.enviadas == [] and m.adaptador.enviados == {} and m.arquivo.objetos == {}


def test_enviar_lote_com_validade_longa_continua_limitado_a_2h(m: Montagem) -> None:
    longo = selar(
        CHAVE_FILA,
        "enviar_lote",
        LOTE.lote_id,
        mensagem_lote(LOTE),
        validade=timedelta(days=30),
        agora=AGORA - timedelta(hours=3),
    )
    assert tratar_enviar_lote(m.ctx, longo) is None
    assert m.adaptador.enviados == {}


def test_id_do_envelope_tem_de_ser_o_lote(m: Montagem) -> None:
    trocado = selar(CHAVE_FILA, "enviar_lote", "outro-lote", mensagem_lote(LOTE), agora=AGORA)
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


def _ficheiro_extrato(*, saldo_final: int | None = None, assinante: str = "BANCO") -> bytes:
    movimentos = (Movimento("KXAB12C3", 25_000_000), Movimento("KXPAG001", -10_000_000))
    extrato = Extrato("BAI", date(2026, 12, 4), 5_000_000, 20_000_000, movimentos)
    claro = CSV_V1.gerar_extrato(extrato)
    if saldo_final is not None:
        claro = claro.replace(b"saldo_final=20000000", f"saldo_final={saldo_final}".encode())
    return PgpFalso(assinante).assinar_e_cifrar(claro, "KIXI")


def test_retorno_valido_vai_para_a_fila_com_o_envelope_certo(m: Montagem) -> None:
    nome = f"RET_KIXI_BAI_contribuicoes_20261204_{LOTE.lote_id}.csv.pgp"
    conteudo = _ficheiro_retorno(recusar=("KXAB12C4",))
    m.adaptador.colocar_retorno(nome, conteudo)

    recolher_retornos(m.ctx, "BAI")

    [(tarefa, args, fila)] = m.enviadas
    assert (tarefa, fila) == (TAREFA_IMPORTAR_RETORNO, "kixi")
    resumo = sha256(conteudo)
    assert args[0]["id"] == resumo and args[0]["kid"] == CHAVE_FILA.kid
    mensagem = abrir(CHAVE_FILA, "importar_retorno", args[0], resumo, agora=AGORA)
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
        (_ficheiro_extrato(assinante="INTRUSO"), "assinatura_invalida", None),
    ],
    ids=["assinatura", "sem-pgp", "total", "extrato-mal-assinado"],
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


def test_a2_extrato_vai_para_importar_extrato(m: Montagem) -> None:
    conteudo = _ficheiro_extrato()
    m.adaptador.colocar_retorno("EXT_BAI_20261204.csv.pgp", conteudo)
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())

    recolher_retornos(m.ctx, "BAI")

    assert sorted(t for t, _, _ in m.enviadas) == [TAREFA_IMPORTAR_EXTRATO, TAREFA_IMPORTAR_RETORNO]
    [extrato] = m.mensagens(TAREFA_IMPORTAR_EXTRATO, "importar_extrato", sha256(conteudo))
    assert extrato == {
        "banco": "BAI",
        "nome": "EXT_BAI_20261204.csv.pgp",
        "sha256": sha256(conteudo),
        "caminho_objeto": "retorno/BAI/2026/12/EXT_BAI_20261204.csv.pgp",
        "recebido_em": "2026-12-04T06:00:03+01:00",
        "valido": True,
        "erro": None,
        "data": "2026-12-04",
        "saldo_inicial": 5_000_000,
        "saldo_final": 20_000_000,
        "movimentos": [
            {"referencia": "KXAB12C3", "valor": 25_000_000},
            {"referencia": "KXPAG001", "valor": -10_000_000},
        ],
    }


def test_a2_extrato_com_saldo_errado_e_invalido_mas_arquivado(m: Montagem) -> None:
    conteudo = _ficheiro_extrato(saldo_final=1)
    m.adaptador.colocar_retorno("EXT_1.csv.pgp", conteudo)
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert m.enviadas[0][0] == TAREFA_IMPORTAR_EXTRATO
    assert (mensagem["valido"], mensagem["erro"], mensagem["movimentos"]) == (
        False,
        "saldo_divergente",
        [],
    )
    assert m.arquivo.objetos["retorno/BAI/2026/12/EXT_1.csv.pgp"] == conteudo


def test_mesmo_nome_com_outro_conteudo_e_arquivado_ao_lado(m: Montagem) -> None:
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    recolher_retornos(m.ctx, "BAI")
    segundo = _ficheiro_retorno(recusar=("KXAB12C3",))
    m.adaptador.colocar_retorno("RET_1.csv.pgp", segundo)
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert mensagem["caminho_objeto"] == (
        f"retorno/BAI/2026/12/{sha256(segundo)[:16]}_RET_1.csv.pgp"
    )
    assert len(m.ficheiros("retorno/")) == 2


def test_falha_ao_publicar_deixa_o_ficheiro_para_a_proxima(m: Montagem) -> None:
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())

    def falha(*_: object) -> None:
        raise ConnectionError("redis em baixo")

    enviar = m.ctx.enviar_tarefa
    m.ctx.enviar_tarefa = falha
    with pytest.raises(ConnectionError):
        recolher_retornos(m.ctx, "BAI")
    assert "RET_1.csv.pgp" in m.adaptador.retornos  # não foi marcado
    assert len(m.ficheiros("retorno/")) == 1  # mas já está arquivado

    m.ctx.enviar_tarefa = enviar
    [mensagem] = recolher_retornos(m.ctx, "BAI")
    assert mensagem["valido"] and len(m.ficheiros("retorno/")) == 1  # sem duplicar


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


def test_envio_e_retorno_ficam_em_pastas_separadas(m: Montagem) -> None:
    tratar_enviar_lote(m.ctx, _pedido())
    m.adaptador.colocar_retorno("RET_1.csv.pgp", _ficheiro_retorno())
    recolher_retornos(m.ctx, "BAI")
    prefixos = {k.split("/", 1)[0] for k in m.arquivo.objetos}
    assert prefixos == {"envio", "retorno", "recibos", "indice"}


def test_ano_e_mes_do_arquivo_vem_da_data_do_lote(m: Montagem) -> None:
    lote = replace(
        LOTE,
        data=date(2027, 1, 25),
        registos=(RegistoInstrucao("KXJAN1", "credito", "0040", 148_500_000),),
    )
    resultado = tratar_enviar_lote(m.ctx, _pedido(lote))
    assert resultado is not None
    assert resultado["caminho_objeto"].startswith("envio/BAI/2027/01/KIXI_BAI_contribuicoes_")


# --- reprocessar (M1) ---------------------------------------------------------------------------


@pytest.mark.parametrize("por", ["sha256", "caminho"])
def test_m1_reprocessar_publica_outra_vez_do_arquivo(m: Montagem, por: str) -> None:
    conteudo = _ficheiro_retorno()
    m.adaptador.colocar_retorno("RET_1.csv.pgp", conteudo)
    [original] = recolher_retornos(m.ctx, "BAI")
    m.enviadas.clear()  # a mensagem perdeu-se na fila

    m.ctx.relogio = lambda: AGORA + timedelta(days=3)
    if por == "sha256":
        reprocessado = reprocessar(m.ctx, resumo=sha256(conteudo))
    else:
        reprocessado = reprocessar(m.ctx, caminho=original["caminho_objeto"])

    assert reprocessado["tarefa"] == TAREFA_IMPORTAR_RETORNO
    [(_, args, _)] = m.enviadas
    publicada = abrir(
        CHAVE_FILA, "importar_retorno", args[0], sha256(conteudo), agora=AGORA + timedelta(days=3)
    )
    assert publicada == original  # o mesmo conteúdo, com o recebido_em original


def test_m1_reprocessar_extrato(m: Montagem) -> None:
    conteudo = _ficheiro_extrato()
    m.adaptador.colocar_retorno("EXT_1.csv.pgp", conteudo)
    recolher_retornos(m.ctx, "BAI")
    m.enviadas.clear()
    assert reprocessar(m.ctx, resumo=sha256(conteudo))["tarefa"] == TAREFA_IMPORTAR_EXTRATO
    assert m.enviadas[0][0] == TAREFA_IMPORTAR_EXTRATO


@pytest.mark.parametrize(
    "argumentos",
    [
        {"resumo": "0" * 64},
        {"caminho": "retorno/BAI/2026/12/nao-existe.pgp"},
        {"caminho": "envio/BAI/2026/12/x.pgp"},
        {"caminho": "retorno/BFA/2026/12/x.pgp"},
        {},
    ],
)
def test_m1_reprocessar_recusa_o_que_nao_esta_no_arquivo(
    m: Montagem, argumentos: dict[str, str]
) -> None:
    with pytest.raises(ValueError):
        reprocessar(m.ctx, **argumentos)
    assert m.enviadas == []


# --- revisão ISO 20022 (A1): uma falha inesperada não pára a recolha do banco ---------------------


class _FormatoQueRebenta:
    """Um formato cuja leitura levanta uma exceção que nenhum código previu."""

    identificador = "teste"
    extensao = ".xml"

    def e_extrato(self, conteudo: bytes) -> bool:
        raise RecursionError("fundo demais")


def test_a1_falha_inesperada_rejeita_o_ficheiro_inteiro(m: Montagem) -> None:
    ctx = replace(
        m.ctx,
        bancos={"BAI": LigacaoBanco("BAI", _FormatoQueRebenta(), "BANCO", lambda: m.adaptador)},  # type: ignore[arg-type]
    )
    for nome in ("RET_A.xml.pgp", "RET_B.xml.pgp"):
        m.adaptador.colocar_retorno(nome, PgpFalso("BANCO").assinar_e_cifrar(b"<x/>", "KIXI"))

    publicadas = recolher_retornos(ctx, "BAI")

    assert [(p["nome"], p["valido"], p["erro"]) for p in publicadas] == [
        ("RET_A.xml.pgp", False, "erro_leitura"),
        ("RET_B.xml.pgp", False, "erro_leitura"),
    ]
    assert set(m.adaptador.processados) == {"RET_A.xml.pgp", "RET_B.xml.pgp"}


def test_a1_um_ficheiro_que_falha_nao_impede_os_seguintes(
    m: Montagem, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kixi_bank_gateway import servico

    original = servico.processar_retorno

    def processar(ctx: Contexto, ligacao: LigacaoBanco, nome: str, conteudo: bytes) -> Any:
        if nome.startswith("RET_A"):
            raise RuntimeError("inesperado")
        return original(ctx, ligacao, nome, conteudo)

    monkeypatch.setattr(servico, "processar_retorno", processar)
    m.adaptador.colocar_retorno("RET_A.csv.pgp", _ficheiro_retorno())
    m.adaptador.colocar_retorno("RET_B.csv.pgp", _ficheiro_retorno())

    publicadas = recolher_retornos(m.ctx, "BAI")

    assert [p["nome"] for p in publicadas] == ["RET_B.csv.pgp"]
    assert "RET_A.csv.pgp" in m.adaptador.retornos  # fica no servidor para a próxima recolha


def test_a1_falha_do_arquivo_continua_a_repetir_a_tarefa(
    m: Montagem, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kixi_bank_gateway import servico

    def processar(*_: Any) -> Any:
        raise ErroArquivo("arquivo_indisponivel")

    monkeypatch.setattr(servico, "processar_retorno", processar)
    m.adaptador.colocar_retorno("RET_A.csv.pgp", _ficheiro_retorno())
    with pytest.raises(ErroArquivo):
        recolher_retornos(m.ctx, "BAI")
