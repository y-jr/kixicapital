"""Formato csv-v1: gerar e ler, e cada causa de rejeição do ficheiro inteiro (TC-10, RF-BAN-03)."""

from dataclasses import replace
from datetime import date

import pytest

from gateway_apoio import lote_exemplo
from kixi_bank_gateway.formato import (
    CSV_V1,
    FORMATOS,
    CodigoErro,
    FicheiroInvalido,
    LoteInvalido,
    Movimento,
    RegistoInstrucao,
    RegistoRetorno,
    Retorno,
    nome_ficheiro_lote,
    obter_formato,
)
from kixi_bank_gateway.formato_iso20022 import FormatoIso20022

LOTE = "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
CONTROLO = f"#KIXI;versao=1;banco=BAI;lote={LOTE};tipo=contribuicoes;data=2026-12-04"


def _retorno(
    linhas: list[str],
    *,
    registos: int | None = None,
    total: int | None = None,
    controlo: str = CONTROLO,
    colunas: str = "referencia;estado;valor;motivo",
    trailer: str | None = None,
) -> bytes:
    n = len(linhas) if registos is None else registos
    t = sum(int(linha.split(";")[2]) for linha in linhas) if total is None else total
    fim = f"#FIM;registos={n};total={t}" if trailer is None else trailer
    texto = "\n".join([f"{controlo};registos={n};total={t}", colunas, *linhas, fim]) + "\n"
    return texto.encode()


VALIDAS = ["KXAB12C3;executado;25000000;", "KXAB12C4;recusado;25000000;SALDO"]


def _rejeita(conteudo: bytes, codigo: CodigoErro, banco: str = "BAI") -> None:
    with pytest.raises(FicheiroInvalido) as exc:
        CSV_V1.ler_retorno(conteudo, banco)
    assert exc.value.codigo is codigo
    assert str(exc.value) == codigo.value


# --- gerar e ler --------------------------------------------------------------------------------


def test_lote_gerado_tem_controlo_colunas_e_trailer() -> None:
    texto = CSV_V1.gerar_lote(lote_exemplo()).decode()
    linhas = texto.splitlines()
    assert linhas[0] == f"{CONTROLO};registos=3;total=60000000"
    assert linhas[1] == "referencia;tipo;conta;valor"
    assert linhas[-1] == "#FIM;registos=3;total=60000000"
    assert texto.endswith("\n") and "\r" not in texto


def test_lote_ida_e_volta() -> None:
    lote = lote_exemplo()
    assert CSV_V1.ler_lote(CSV_V1.gerar_lote(lote), "BAI") == lote


def test_retorno_ida_e_volta() -> None:
    retorno = Retorno(
        LOTE,
        "BAI",
        "contribuicoes",
        date(2026, 12, 4),
        (
            RegistoRetorno("KXAB12C3", "executado", 25_000_000),
            RegistoRetorno("KXAB12C4", "recusado", 25_000_000, "SALDO"),
        ),
    )
    assert CSV_V1.ler_retorno(CSV_V1.gerar_retorno(retorno), "BAI") == retorno


def test_retorno_valido() -> None:
    retorno = CSV_V1.ler_retorno(_retorno(VALIDAS), "BAI")
    assert retorno.lote_id == LOTE and retorno.total == 50_000_000
    assert [r.estado for r in retorno.registos] == ["executado", "recusado"]
    assert retorno.registos[1].motivo == "SALDO"


def test_aceita_crlf() -> None:
    conteudo = _retorno(VALIDAS).replace(b"\n", b"\r\n")
    assert len(CSV_V1.ler_retorno(conteudo, "BAI").registos) == 2


def test_nome_do_ficheiro_segue_o_contrato() -> None:
    assert (
        nome_ficheiro_lote(lote_exemplo(), CSV_V1)
        == f"KIXI_BAI_contribuicoes_20261204_{LOTE}.csv.pgp"
    )


def test_lote_do_retorno_mesmo_com_ficheiro_invalido() -> None:
    assert CSV_V1.lote_do_retorno(_retorno(VALIDAS, total=1)) == LOTE
    assert CSV_V1.lote_do_retorno(b"lixo") is None


def test_registo_nao_mostra_a_conta() -> None:
    assert "0040" not in repr(RegistoInstrucao("KX1", "debito", "004000001234567890123", 1))


# --- rejeição do retorno inteiro (TC-10) --------------------------------------------------------


def test_tc10_total_errado() -> None:
    _rejeita(
        _retorno(VALIDAS, total=1, trailer="#FIM;registos=2;total=1"), CodigoErro.TOTAL_DIVERGENTE
    )


def test_tc10_numero_de_registos_errado() -> None:
    _rejeita(
        _retorno(VALIDAS, registos=3, trailer="#FIM;registos=3;total=50000000"),
        CodigoErro.REGISTOS_DIVERGENTE,
    )


def test_tc10_trailer_diferente_do_cabecalho() -> None:
    _rejeita(
        _retorno(VALIDAS, trailer="#FIM;registos=2;total=49999999"), CodigoErro.TRAILER_DIVERGENTE
    )


def test_tc10_trailer_em_falta() -> None:
    conteudo = b"\n".join(_retorno(VALIDAS).splitlines()[:-1]) + b"\n"
    _rejeita(conteudo, CodigoErro.TRAILER_EM_FALTA)


def test_tc10_trailer_mal_formado() -> None:
    _rejeita(_retorno(VALIDAS, trailer="#FIM;total=50000000"), CodigoErro.TRAILER_DIVERGENTE)


def test_tc10_banco_errado() -> None:
    _rejeita(_retorno(VALIDAS), CodigoErro.BANCO_DIVERGENTE, banco="BFA")


def test_tc10_versao_errada() -> None:
    _rejeita(
        _retorno(VALIDAS, controlo=CONTROLO.replace("versao=1", "versao=2")),
        CodigoErro.VERSAO_NAO_SUPORTADA,
    )


def test_tc10_estado_desconhecido() -> None:
    _rejeita(_retorno(["KXAB12C3;pendente;25000000;"]), CodigoErro.ESTADO_INVALIDO)


@pytest.mark.parametrize(
    "linha",
    ["KXAB12C3;recusado;25000000;", "KXAB12C3;executado;25000000;SALDO", "KXAB12C3;recusado;1;A B"],
)
def test_tc10_motivo_incoerente(linha: str) -> None:
    _rejeita(_retorno([linha]), CodigoErro.MOTIVO_INVALIDO)


def test_tc10_referencia_duplicada() -> None:
    _rejeita(
        _retorno(["KXAB12C3;executado;1;", "KXAB12C3;executado;2;"]),
        CodigoErro.REFERENCIA_DUPLICADA,
    )


@pytest.mark.parametrize("referencia", ["kxab12c3", "KX-1", "", "A" * 36, "KXÁ1", "r1"])
def test_tc10_referencia_invalida(referencia: str) -> None:
    _rejeita(_retorno([f"{referencia};executado;1;"]), CodigoErro.REFERENCIA_INVALIDA)


@pytest.mark.parametrize("valor", ["0", "-1", "01", "1.5", "1e3", "x", "1" * 16])
def test_tc10_valor_invalido(valor: str) -> None:
    conteudo = _retorno([f"KXAB12C3;executado;{valor};"], registos=1, total=1)
    _rejeita(conteudo, CodigoErro.VALOR_INVALIDO)


@pytest.mark.parametrize("linha", ["KXAB12C3;executado;1", "KXAB12C3;executado;1;;", ""])
def test_tc10_linha_mal_formada(linha: str) -> None:
    _rejeita(_retorno([linha], registos=1, total=1), CodigoErro.LINHA_MAL_FORMADA)


def test_tc10_sem_registos() -> None:
    _rejeita(_retorno([], registos=0, total=0), CodigoErro.SEM_REGISTOS)


def test_tc10_colunas_trocadas() -> None:
    _rejeita(
        _retorno(VALIDAS, colunas="referencia;valor;estado;motivo"), CodigoErro.COLUNAS_INVALIDAS
    )


def test_tc10_colunas_do_lote_num_retorno() -> None:
    _rejeita(CSV_V1.gerar_lote(lote_exemplo()), CodigoErro.COLUNAS_INVALIDAS)


def test_tc10_cabecalho_em_falta() -> None:
    _rejeita(
        b"referencia;estado;valor;motivo\nKXAB12C3;executado;1;\n", CodigoErro.CONTROLO_EM_FALTA
    )


@pytest.mark.parametrize(
    "controlo",
    [
        f"#KIXI;versao=1;banco=BAI;lote={LOTE};data=2026-12-04",  # sem tipo
        f"#KIXI;banco=BAI;versao=1;lote={LOTE};tipo=contribuicoes;data=2026-12-04",  # ordem
        f"#KIXI;versao=1;banco=BAI;lote={LOTE};tipo=contribuicoes;data=2026-12-04;extra=1",
        f"#KIXI;versao=1;banco=BAI;lote={LOTE};tipo=contribuicoes;data=",
    ],
)
def test_tc10_cabecalho_mal_formado(controlo: str) -> None:
    _rejeita(_retorno(VALIDAS, controlo=controlo), CodigoErro.CONTROLO_MAL_FORMADO)


def test_tc10_registos_nao_numerico_no_cabecalho() -> None:
    texto = _retorno(VALIDAS).decode().replace("registos=2;total", "registos=+2;total", 1)
    _rejeita(texto.encode(), CodigoErro.CONTROLO_MAL_FORMADO)


def test_tc10_tipo_de_lote_desconhecido() -> None:
    _rejeita(
        _retorno(VALIDAS, controlo=CONTROLO.replace("contribuicoes", "outro")),
        CodigoErro.TIPO_LOTE_INVALIDO,
    )


@pytest.mark.parametrize("data", ["2026-13-01", "04/12/2026", "2026-12-4"])
def test_tc10_data_invalida(data: str) -> None:
    _rejeita(
        _retorno(VALIDAS, controlo=CONTROLO.replace("2026-12-04", data)), CodigoErro.DATA_INVALIDA
    )


def test_tc10_lote_com_caracteres_perigosos() -> None:
    _rejeita(_retorno(VALIDAS, controlo=CONTROLO.replace(LOTE, "../x")), CodigoErro.LOTE_INVALIDO)


@pytest.mark.parametrize("conteudo", [b"\xef\xbb\xbf" + _retorno(VALIDAS), b"\xff\xfe#KIXI"])
def test_tc10_codificacao(conteudo: bytes) -> None:
    _rejeita(conteudo, CodigoErro.CODIFICACAO)


def test_tc10_linhas_depois_do_trailer() -> None:
    conteudo = _retorno(VALIDAS) + b"KXAB12C9;executado;1;\n"
    _rejeita(conteudo, CodigoErro.TRAILER_EM_FALTA)


def test_erro_nao_leva_dados_do_ficheiro() -> None:
    with pytest.raises(FicheiroInvalido) as exc:
        CSV_V1.ler_retorno(_retorno(["KXAB12C3;executado;77777777;"], total=1), "BAI")
    assert "7777" not in str(exc.value)


# --- validação do lote antes de gerar -----------------------------------------------------------


@pytest.mark.parametrize(
    ("alteracao", "codigo"),
    [
        ({"banco": "bai"}, CodigoErro.BANCO_INVALIDO),
        ({"lote_id": "a;b"}, CodigoErro.LOTE_INVALIDO),
        ({"tipo": "outro"}, CodigoErro.TIPO_LOTE_INVALIDO),
        ({"registos": ()}, CodigoErro.SEM_REGISTOS),
    ],
)
def test_lote_invalido(alteracao: dict[str, object], codigo: CodigoErro) -> None:
    with pytest.raises(LoteInvalido) as exc:
        CSV_V1.gerar_lote(replace(lote_exemplo(), **alteracao))  # type: ignore[arg-type]
    assert exc.value.codigo == codigo.value


@pytest.mark.parametrize(
    ("registo", "codigo"),
    [
        (RegistoInstrucao("kx1", "debito", "0040", 1), CodigoErro.REFERENCIA_INVALIDA),
        (RegistoInstrucao("A" * 36, "debito", "0040", 1), CodigoErro.REFERENCIA_INVALIDA),
        (RegistoInstrucao("KXAB12C3", "debito", "0040", 1), CodigoErro.REFERENCIA_DUPLICADA),
        (RegistoInstrucao("KX9", "transferencia", "0040", 1), CodigoErro.TIPO_INVALIDO),
        (RegistoInstrucao("KX9", "debito", "00;40", 1), CodigoErro.CONTA_INVALIDA),
        (RegistoInstrucao("KX9", "debito", "0040", 0), CodigoErro.VALOR_INVALIDO),
        (RegistoInstrucao("KX9", "debito", "0040", -5), CodigoErro.VALOR_INVALIDO),
        (RegistoInstrucao("KX9", "debito", "0040", True), CodigoErro.VALOR_INVALIDO),
        (RegistoInstrucao("KX9", "debito", "0040", 1.5), CodigoErro.VALOR_INVALIDO),  # type: ignore[arg-type]
    ],
)
def test_registo_invalido(registo: RegistoInstrucao, codigo: CodigoErro) -> None:
    lote = lote_exemplo()
    with pytest.raises(LoteInvalido) as exc:
        CSV_V1.gerar_lote(replace(lote, registos=(*lote.registos, registo)))
    assert exc.value.codigo == codigo.value


# --- interface ----------------------------------------------------------------------------------


def test_formatos_registados() -> None:
    assert obter_formato("csv-v1") is CSV_V1
    assert "iso20022-v1" not in FORMATOS  # TODO: entra quando estiver implementado
    with pytest.raises(ValueError):
        obter_formato("posicional")


def test_esqueleto_iso20022_ainda_nao_implementado() -> None:
    formato = FormatoIso20022()
    with pytest.raises(NotImplementedError):
        formato.gerar_lote(lote_exemplo())
    with pytest.raises(NotImplementedError):
        formato.ler_retorno(b"", "BAI")


# --- extrato da conta FLG (A2) ------------------------------------------------------------------

EXT = "#KIXI;versao=1;banco=BAI;tipo=extrato;data=2026-12-04"


def _extrato(
    movimentos: list[str],
    *,
    saldo_inicial: int = 5_000_000,
    saldo_final: int | None = None,
    registos: int | None = None,
    trailer: str | None = None,
    controlo: str = EXT,
    colunas: str = "referencia;valor",
) -> bytes:
    soma = sum(int(m.split(";")[1]) for m in movimentos) if saldo_final is None else 0
    final = saldo_inicial + soma if saldo_final is None else saldo_final
    n = len(movimentos) if registos is None else registos
    fim = f"#FIM;registos={n};saldo_final={final}" if trailer is None else trailer
    cabecalho = f"{controlo};saldo_inicial={saldo_inicial};saldo_final={final};registos={n}"
    return ("\n".join([cabecalho, colunas, *movimentos, fim]) + "\n").encode()


MOVIMENTOS = ["KXAB12C3;25000000", "KXPAG001;-10000000"]


def _rejeita_extrato(conteudo: bytes, codigo: CodigoErro, banco: str = "BAI") -> None:
    with pytest.raises(FicheiroInvalido) as exc:
        CSV_V1.ler_extrato(conteudo, banco)
    assert exc.value.codigo is codigo


def test_extrato_valido_e_ida_e_volta() -> None:
    extrato = CSV_V1.ler_extrato(_extrato(MOVIMENTOS), "BAI")
    assert (extrato.saldo_inicial, extrato.saldo_final) == (5_000_000, 20_000_000)
    assert extrato.movimentos == (
        Movimento("KXAB12C3", 25_000_000),
        Movimento("KXPAG001", -10_000_000),
    )
    assert CSV_V1.ler_extrato(CSV_V1.gerar_extrato(extrato), "BAI") == extrato
    assert CSV_V1.e_extrato(_extrato(MOVIMENTOS))
    assert not CSV_V1.e_extrato(_retorno(VALIDAS))


def test_extrato_sem_movimentos_e_valido() -> None:
    extrato = CSV_V1.ler_extrato(_extrato([], saldo_inicial=7), "BAI")
    assert extrato.movimentos == () and extrato.saldo_final == 7


def test_extrato_saldo_que_nao_bate() -> None:
    _rejeita_extrato(_extrato(MOVIMENTOS, saldo_final=20_000_001), CodigoErro.SALDO_DIVERGENTE)


def test_extrato_numero_de_registos_errado() -> None:
    _rejeita_extrato(_extrato(MOVIMENTOS, registos=3), CodigoErro.REGISTOS_DIVERGENTE)


def test_extrato_trailer_divergente() -> None:
    _rejeita_extrato(
        _extrato(MOVIMENTOS, trailer="#FIM;registos=2;saldo_final=1"), CodigoErro.TRAILER_DIVERGENTE
    )


@pytest.mark.parametrize("valor", ["0", "+5", "--5", "1.5", "-0", "05", "1" * 16])
def test_extrato_valor_invalido(valor: str) -> None:
    _rejeita_extrato(_extrato([f"KX1;{valor}"], saldo_final=0), CodigoErro.VALOR_INVALIDO)


def test_extrato_referencia_duplicada_e_invalida() -> None:
    _rejeita_extrato(_extrato(["KX1;1", "KX1;2"]), CodigoErro.REFERENCIA_DUPLICADA)
    _rejeita_extrato(_extrato(["kx1;1"]), CodigoErro.REFERENCIA_INVALIDA)


def test_extrato_banco_colunas_e_cabecalho() -> None:
    _rejeita_extrato(_extrato(MOVIMENTOS), CodigoErro.BANCO_DIVERGENTE, banco="BFA")
    _rejeita_extrato(
        _extrato(MOVIMENTOS, colunas="referencia;estado;valor;motivo"), CodigoErro.COLUNAS_INVALIDAS
    )
    _rejeita_extrato(
        _extrato(MOVIMENTOS, controlo=EXT.replace("data=", "dia=")), CodigoErro.CONTROLO_MAL_FORMADO
    )
    _rejeita_extrato(
        _extrato(MOVIMENTOS, controlo=EXT.replace("2026-12-04", "2026-13-04")),
        CodigoErro.DATA_INVALIDA,
    )
    _rejeita_extrato(_extrato(["KX1;1;x"]), CodigoErro.LINHA_MAL_FORMADA)


def test_extrato_nao_e_lido_como_retorno() -> None:
    _rejeita(_extrato(MOVIMENTOS), CodigoErro.CONTROLO_MAL_FORMADO)
