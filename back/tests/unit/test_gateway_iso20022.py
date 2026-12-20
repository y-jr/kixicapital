"""Formato iso20022-v1: gerar e ler as 4 mensagens contra os XSD oficiais, e cada causa de
rejeição do ficheiro inteiro (TC-10, RF-BAN-03)."""

import hashlib
from dataclasses import replace
from datetime import date

import pytest

from gateway_apoio import lote_exemplo
from kixi_bank_gateway.formato import (
    CodigoErro,
    Extrato,
    FicheiroInvalido,
    Lote,
    LoteInvalido,
    Movimento,
    RegistoInstrucao,
    RegistoRetorno,
    Retorno,
    criar_formato,
    nome_ficheiro_lote,
)
from kixi_bank_gateway.formato_iso20022 import (
    CAMT_053,
    PAIN_001,
    PAIN_002,
    PAIN_008,
    PASTA_XSD,
    FormatoIso20022,
    esquema,
)
from kixi_bank_gateway.formato_iso20022 import _analisar as analisar

CONTA_FLG = "AO06004000001111111111101"
ISO = FormatoIso20022(conta_flg=CONTA_FLG)
LOTE = lote_exemplo()
PAGAMENTOS = Lote(
    LOTE.lote_id,
    "BAI",
    "pagamentos",
    date(2026, 12, 9),
    (RegistoInstrucao("KXPAG001", "credito", "004000001234567890123", 148_500_000),),
)
RETORNO = Retorno(
    LOTE.lote_id,
    "BAI",
    "contribuicoes",
    date(2026, 12, 4),
    (
        RegistoRetorno("KXAB12C3", "executado", 25_000_000, ""),
        RegistoRetorno("KXAB12C4", "recusado", 25_000_000, "AM04"),
        RegistoRetorno("KXAB12C5", "executado", 10_000_000, ""),
    ),
)
EXTRATO = Extrato(
    "BAI",
    date(2026, 12, 4),
    -50_000,
    34_950_000,
    (Movimento("KXAB12C3", 25_000_000), Movimento("KXAB12C5", 10_000_000)),
)


def _rejeita(chamada, codigo: CodigoErro) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(FicheiroInvalido) as exc:
        chamada()
    assert exc.value.codigo is codigo
    assert str(exc.value) == codigo.value  # só o código: nada do ficheiro (contas, valores)


def _retorno(*trocas: tuple[str, str], retorno: Retorno = RETORNO) -> bytes:
    texto = ISO.gerar_retorno(retorno).decode()
    for antes, depois in trocas:
        assert antes in texto, antes
        texto = texto.replace(antes, depois, 1)
    return texto.encode()


def _extrato(*trocas: tuple[str, str], extrato: Extrato = EXTRATO) -> bytes:
    texto = ISO.gerar_extrato(extrato).decode()
    for antes, depois in trocas:
        assert antes in texto, antes
        texto = texto.replace(antes, depois, 1)
    return texto.encode()


# --- XSD ---------------------------------------------------------------------------------------


def test_xsd_sem_alteracoes() -> None:
    """Os XSD são os publicados pela ISO 20022 (SHA-256 em xsd/LEIA-ME.md)."""
    esperados = {
        PAIN_008: "7edf4e4ce34c47a5567af6a327e22af4ed4007f715822af9f353c94ecc10f5ba",
        PAIN_001: "de038b373e47b0077b1832ddd81f4b2f1eb25d35721f62da1e38b7f5a09fda24",
        PAIN_002: "2f9f8d0e9891fa9f31ccf0576397afe501614384d688ae6e43ba694b3d24b0cf",
        CAMT_053: "338e9cb0c9989b5181802a7b773eece070d6815fc9d6483ac0579117bc24ccba",
    }
    for mensagem, sha in esperados.items():
        conteudo = (PASTA_XSD / f"{mensagem}.xsd").read_bytes()
        assert hashlib.sha256(conteudo).hexdigest() == sha, mensagem


# --- lotes (Kixi → banco) -----------------------------------------------------------------------


def test_contribuicoes_em_pain008_valido_e_ida_e_volta() -> None:
    conteudo = ISO.gerar_lote(LOTE)
    raiz = analisar(conteudo)
    assert raiz.tag == "{urn:iso:std:iso:20022:tech:xsd:pain.008.001.08}Document"
    assert esquema(PAIN_008).is_valid(raiz)
    texto = conteudo.decode()
    assert "<MsgId>0193a1b2c3d47e5f8a9b0c1d2e3f4a5b</MsgId>" in texto  # uuid sem hífens
    assert "<NbOfTxs>3</NbOfTxs>" in texto and "<CtrlSum>600000.00</CtrlSum>" in texto
    assert '<InstdAmt Ccy="AOA">250000.00</InstdAmt>' in texto
    assert "<ReqdColltnDt>2026-12-04</ReqdColltnDt>" in texto
    assert ISO.ler_lote(conteudo, "BAI") == LOTE


def test_pagamentos_em_pain001_valido_e_ida_e_volta() -> None:
    conteudo = ISO.gerar_lote(PAGAMENTOS)
    raiz = analisar(conteudo)
    assert raiz.tag == "{urn:iso:std:iso:20022:tech:xsd:pain.001.001.09}Document"
    assert esquema(PAIN_001).is_valid(raiz)
    assert ISO.ler_lote(conteudo, "BAI") == PAGAMENTOS


@pytest.mark.parametrize("tipo", ["comissoes", "receita"])
def test_comissoes_e_receita_tambem_em_pain001(tipo: str) -> None:
    lote = replace(PAGAMENTOS, tipo=tipo)
    assert b"pain.001.001.09" in ISO.gerar_lote(lote)
    assert ISO.ler_lote(ISO.gerar_lote(lote), "BAI") == lote


def test_conta_em_iban_ou_em_outro_identificador() -> None:
    texto = ISO.gerar_lote(LOTE).decode()
    assert "<IBAN>AO06004000005555555555512</IBAN>" in texto
    assert "<Othr><Id>004000001234567890123</Id></Othr>" in texto
    assert f"<CdtrAcct><Id><IBAN>{CONTA_FLG}</IBAN></Id></CdtrAcct>" in texto  # o FLG é o credor


def test_agente_pelo_codigo_ou_pelo_bic() -> None:
    assert "<FinInstnId><Othr><Id>BAI</Id></Othr></FinInstnId>" in ISO.gerar_lote(LOTE).decode()
    com_bic = FormatoIso20022(conta_flg=CONTA_FLG, bic="BAIPAOLU")
    conteudo = com_bic.gerar_lote(LOTE)
    assert "<FinInstnId><BICFI>BAIPAOLU</BICFI></FinInstnId>" in conteudo.decode()
    assert com_bic.ler_lote(conteudo, "BAI") == LOTE


def test_sem_nomes_dos_participantes() -> None:
    """Só a Kixi tem nome no ficheiro; os participantes vão só pela conta (a confirmar)."""
    texto = ISO.gerar_lote(LOTE).decode()
    assert texto.count("<Nm>") == 2  # InitgPty e Cdtr, ambos "KIXI CAPITAL"
    assert "<Dbtr />" in texto


def test_nome_do_ficheiro_em_xml() -> None:
    assert nome_ficheiro_lote(LOTE, ISO).endswith(f"_{LOTE.lote_id}.xml.pgp")


@pytest.mark.parametrize(
    ("lote", "codigo"),
    [
        (replace(LOTE, lote_id="lote-1"), CodigoErro.LOTE_INVALIDO),
        (replace(LOTE, lote_id=LOTE.lote_id.upper()), CodigoErro.LOTE_INVALIDO),
        (replace(LOTE, lote_id=LOTE.lote_id.replace("-", "")), CodigoErro.LOTE_INVALIDO),
        (replace(LOTE, tipo="pagamentos"), CodigoErro.TIPO_INVALIDO),  # débitos num pain.001
        (replace(PAGAMENTOS, tipo="contribuicoes"), CodigoErro.TIPO_INVALIDO),
        (replace(LOTE, registos=()), CodigoErro.SEM_REGISTOS),
        (
            replace(LOTE, registos=(RegistoInstrucao("kx-1", "debito", "0040", 1),)),
            CodigoErro.REFERENCIA_INVALIDA,
        ),
    ],
)
def test_lote_invalido(lote: Lote, codigo: CodigoErro) -> None:
    with pytest.raises(LoteInvalido) as exc:
        ISO.gerar_lote(lote)
    assert exc.value.codigo == codigo.value


def test_banco_le_o_lote_com_as_mesmas_regras() -> None:
    conteudo = ISO.gerar_lote(LOTE)
    _rejeita(lambda: ISO.ler_lote(conteudo, "BFA"), CodigoErro.BANCO_DIVERGENTE)
    errado = conteudo.replace(b"<NbOfTxs>3</NbOfTxs>", b"<NbOfTxs>4</NbOfTxs>", 1)
    _rejeita(lambda: ISO.ler_lote(errado, "BAI"), CodigoErro.REGISTOS_DIVERGENTE)
    errado = conteudo.replace(b"<CtrlSum>600000.00</CtrlSum>", b"<CtrlSum>1.00</CtrlSum>", 1)
    _rejeita(lambda: ISO.ler_lote(errado, "BAI"), CodigoErro.TOTAL_DIVERGENTE)


# --- retorno (pain.002) -------------------------------------------------------------------------


def test_retorno_valido_e_ida_e_volta() -> None:
    conteudo = ISO.gerar_retorno(RETORNO)
    assert esquema(PAIN_002).is_valid(analisar(conteudo))
    assert ISO.ler_retorno(conteudo, "BAI") == RETORNO
    assert not ISO.e_extrato(conteudo)


def test_retorno_de_pagamentos() -> None:
    retorno = Retorno(
        LOTE.lote_id,
        "BAI",
        "pagamentos",
        date(2026, 12, 9),
        (RegistoRetorno("KXPAG001", "executado", 148_500_000, ""),),
    )
    conteudo = ISO.gerar_retorno(retorno)
    assert b"<OrgnlMsgNmId>pain.001.001.09</OrgnlMsgNmId>" in conteudo
    assert ISO.ler_retorno(conteudo, "BAI") == retorno


def test_lote_do_retorno_mesmo_com_ficheiro_invalido() -> None:
    assert ISO.lote_do_retorno(_retorno(("<OrgnlCtrlSum>600000.00", "<OrgnlCtrlSum>1.00"))) == (
        LOTE.lote_id
    )
    assert ISO.lote_do_retorno(b"lixo") is None
    assert ISO.lote_do_retorno(ISO.gerar_lote(LOTE)) is None  # não é um pain.002


def test_retorno_sem_identificacao_do_banco_e_aceite() -> None:
    """Sem InitgPty aceita-se: o ficheiro já veio assinado com a chave PGP do banco."""
    sem = _retorno(("<InitgPty><Id><OrgId><Othr><Id>BAI</Id></Othr></OrgId></Id></InitgPty>", ""))
    assert ISO.ler_retorno(sem, "BAI") == RETORNO


def test_retorno_com_valores_sem_casas_decimais() -> None:
    conteudo = _retorno(('Ccy="AOA">100000.00<', 'Ccy="AOA">100000<'))
    assert ISO.ler_retorno(conteudo, "BAI").registos[2].valor == 10_000_000


BOMBA = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.002.001.10">&lol2;</Document>"""
XXE = b"""<?xml version="1.0"?>
<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.002.001.10">&x;</Document>"""


@pytest.mark.parametrize(
    ("conteudo", "codigo"),
    [
        (b"", CodigoErro.XML_MAL_FORMADO),
        (b"#KIXI;versao=1;banco=BAI", CodigoErro.XML_MAL_FORMADO),
        (BOMBA, CodigoErro.XML_MAL_FORMADO),
        (XXE, CodigoErro.XML_MAL_FORMADO),
        (_retorno(("</Document>", "")), CodigoErro.XML_MAL_FORMADO),
        (ISO.gerar_lote(LOTE), CodigoErro.MENSAGEM_DESCONHECIDA),  # um pain.008 como retorno
        (_retorno(("pain.002.001.10", "pain.002.001.03")), CodigoErro.MENSAGEM_DESCONHECIDA),
        (_retorno(("<OrgnlMsgId>", "<Xpto>1</Xpto><OrgnlMsgId>")), CodigoErro.ESQUEMA_INVALIDO),
        (
            _retorno(("<TxSts>ACSC</TxSts>", "<TxSts>ACSC</TxSts><TxSts>ACSC</TxSts>")),
            CodigoErro.ESQUEMA_INVALIDO,
        ),
        (_retorno(("BAI</Id>", "BFA</Id>")), CodigoErro.BANCO_DIVERGENTE),
        (_retorno(("<OrgnlMsgId>0193a1b2", "<OrgnlMsgId>zz93a1b2")), CodigoErro.LOTE_INVALIDO),
        (
            _retorno(("<OrgnlMsgNmId>pain.008.001.08", "<OrgnlMsgNmId>pain.008.001.02")),
            CodigoErro.MENSAGEM_DESCONHECIDA,
        ),
        (
            _retorno(("<OrgnlMsgNmId>pain.008.001.08", "<OrgnlMsgNmId>pain.001.001.09")),
            CodigoErro.TIPO_LOTE_INVALIDO,
        ),  # contribuições não vão em pain.001
        (
            _retorno(("<OrgnlPmtInfId>contribuicoes", "<OrgnlPmtInfId>outra")),
            CodigoErro.TIPO_LOTE_INVALIDO,
        ),
        (_retorno(("<OrgnlNbOfTxs>3</OrgnlNbOfTxs>", "")), CodigoErro.CONTROLO_EM_FALTA),
        (_retorno(("<OrgnlCtrlSum>600000.00</OrgnlCtrlSum>", "")), CodigoErro.CONTROLO_EM_FALTA),
        (_retorno(("<OrgnlNbOfTxs>3<", "<OrgnlNbOfTxs>2<")), CodigoErro.REGISTOS_DIVERGENTE),
        (
            _retorno(("<OrgnlCtrlSum>600000.00<", "<OrgnlCtrlSum>600000.01<")),
            CodigoErro.TOTAL_DIVERGENTE,
        ),
        (
            _retorno(("<OrgnlCtrlSum>600000.00<", "<OrgnlCtrlSum>600000.123<")),
            CodigoErro.CONTROLO_MAL_FORMADO,
        ),
        # Os totais do PmtInf também têm de bater (o segundo OrgnlCtrlSum é o do PmtInf).
        (
            _retorno(
                ("<OrgnlCtrlSum>600000.00<", "<OrgnlCtrlSum>600000.00<"),
                (
                    "<OrgnlPmtInfId>contribuicoes</OrgnlPmtInfId><OrgnlNbOfTxs>3",
                    "<OrgnlPmtInfId>contribuicoes</OrgnlPmtInfId><OrgnlNbOfTxs>9",
                ),
            ),
            CodigoErro.REGISTOS_DIVERGENTE,
        ),
        (_retorno(('Ccy="AOA">250000.00', 'Ccy="USD">250000.00')), CodigoErro.MOEDA_INVALIDA),
        (_retorno(('Ccy="AOA">250000.00', 'Ccy="AOA">250000.001')), CodigoErro.VALOR_INVALIDO),
        (_retorno(('Ccy="AOA">250000.00', 'Ccy="AOA">0')), CodigoErro.VALOR_INVALIDO),
        (
            _retorno(("<OrgnlEndToEndId>KXAB12C4", "<OrgnlEndToEndId>KXAB12C3")),
            CodigoErro.REFERENCIA_DUPLICADA,
        ),
        (
            _retorno(("<OrgnlEndToEndId>KXAB12C4", "<OrgnlEndToEndId>kx-12")),
            CodigoErro.REFERENCIA_INVALIDA,
        ),
        (
            _retorno(("<OrgnlEndToEndId>KXAB12C4</OrgnlEndToEndId>", "")),
            CodigoErro.REFERENCIA_INVALIDA,
        ),
        (_retorno(("<TxSts>ACSC</TxSts>", "<TxSts>PDNG</TxSts>")), CodigoErro.ESTADO_INVALIDO),
        (
            _retorno(("<StsRsnInf><Rsn><Cd>AM04</Cd></Rsn></StsRsnInf>", "")),
            CodigoErro.MOTIVO_INVALIDO,
        ),  # recusado sem motivo
        (
            _retorno(
                (
                    "<TxSts>ACSC</TxSts>",
                    "<TxSts>ACSC</TxSts><StsRsnInf><Rsn><Cd>AM04</Cd></Rsn></StsRsnInf>",
                )
            ),
            CodigoErro.MOTIVO_INVALIDO,
        ),  # executado com motivo
    ],
)
def test_tc10_retorno_rejeitado_inteiro(conteudo: bytes, codigo: CodigoErro) -> None:
    _rejeita(lambda: ISO.ler_retorno(conteudo, "BAI"), codigo)


def test_tc10_retorno_sem_instrucoes() -> None:
    sem = Retorno(LOTE.lote_id, "BAI", "contribuicoes", date(2026, 12, 4), ())
    _rejeita(lambda: ISO.ler_retorno(ISO.gerar_retorno(sem), "BAI"), CodigoErro.SEM_REGISTOS)


# --- extrato da conta FLG (camt.053) ------------------------------------------------------------


def test_extrato_valido_e_ida_e_volta() -> None:
    conteudo = ISO.gerar_extrato(EXTRATO)
    assert esquema(CAMT_053).is_valid(analisar(conteudo))
    assert ISO.e_extrato(conteudo)
    assert ISO.ler_extrato(conteudo, "BAI") == EXTRATO  # saldo inicial devedor (DBIT)


def test_extrato_sem_movimentos_e_com_pagamento() -> None:
    vazio = Extrato("BAI", date(2026, 12, 4), 7, 7, ())
    assert ISO.ler_extrato(ISO.gerar_extrato(vazio), "BAI") == vazio
    pagamento = Extrato(
        "BAI", date(2026, 12, 9), 150_000_000, 1_500_000, (Movimento("KXPAG001", -148_500_000),)
    )
    assert ISO.ler_extrato(ISO.gerar_extrato(pagamento), "BAI") == pagamento


def test_e_extrato_com_lixo() -> None:
    assert not ISO.e_extrato(b"lixo")
    assert not ISO.e_extrato(BOMBA)


@pytest.mark.parametrize(
    ("conteudo", "codigo"),
    [
        (_extrato((CONTA_FLG, "AO06004000009999999999999")), CodigoErro.CONTA_DIVERGENTE),
        (
            _extrato(("<Svcr><FinInstnId><Othr><Id>BAI", "<Svcr><FinInstnId><Othr><Id>BFA")),
            CodigoErro.BANCO_DIVERGENTE,
        ),
        (_extrato(("<Ccy>AOA</Ccy>", "<Ccy>USD</Ccy>")), CodigoErro.MOEDA_INVALIDA),
        (_extrato(('Ccy="AOA">250000.00', 'Ccy="EUR">250000.00')), CodigoErro.MOEDA_INVALIDA),
        (_extrato(("<Cd>CLBD</Cd>", "<Cd>ITBD</Cd>")), CodigoErro.CONTROLO_EM_FALTA),
        (_extrato(("<Cd>CLBD</Cd>", "<Cd>OPBD</Cd>")), CodigoErro.CONTROLO_EM_FALTA),
        (_extrato(('Ccy="AOA">349500.00', 'Ccy="AOA">349500.01')), CodigoErro.SALDO_DIVERGENTE),
        (
            _extrato(("<CdtDbtInd>CRDT</CdtDbtInd><Sts>", "<CdtDbtInd>DBIT</CdtDbtInd><Sts>")),
            CodigoErro.SALDO_DIVERGENTE,
        ),
        (_extrato(("<NbOfNtries>2<", "<NbOfNtries>3<")), CodigoErro.REGISTOS_DIVERGENTE),
        (_extrato(("<Sts><Cd>BOOK</Cd>", "<Sts><Cd>PDNG</Cd>")), CodigoErro.ESTADO_INVALIDO),
        (
            _extrato(("<EndToEndId>KXAB12C5", "<EndToEndId>KXAB12C3")),
            CodigoErro.REFERENCIA_DUPLICADA,
        ),
        (
            _extrato(
                (
                    "<NtryDtls><TxDtls><Refs><EndToEndId>KXAB12C3</EndToEndId></Refs></TxDtls>"
                    "</NtryDtls>",
                    "",
                )
            ),
            CodigoErro.LINHA_MAL_FORMADA,
        ),
        (_extrato(("<Stmt>", "<Stmt><Xpto />")), CodigoErro.ESQUEMA_INVALIDO),
    ],
)
def test_tc10_extrato_rejeitado_inteiro(conteudo: bytes, codigo: CodigoErro) -> None:
    _rejeita(lambda: ISO.ler_extrato(conteudo, "BAI"), codigo)


# --- configuração ------------------------------------------------------------------------------


def test_criar_formato_iso_exige_conta_flg_e_esconde_a_conta() -> None:
    with pytest.raises(ValueError):
        criar_formato("iso20022-v1")
    formato = criar_formato("iso20022-v1", conta_flg=CONTA_FLG, bic="BAIPAOLU")
    assert isinstance(formato, FormatoIso20022)
    assert CONTA_FLG not in repr(formato)
    with pytest.raises(ValueError):
        FormatoIso20022(conta_flg="conta com espaços")
    with pytest.raises(ValueError):
        FormatoIso20022(conta_flg=CONTA_FLG, bic="XPTO")


# --- revisão de segurança: limites, estados e espaços -------------------------------------------


def _aninhado(niveis: int) -> str:
    return "<a>" * niveis + "</a>" * niveis


@pytest.mark.parametrize(
    "conteudo",
    [
        # Dados suplementares (xs:any) com 500 níveis: rebentava o xmlschema (RecursionError).
        _retorno(
            (
                "</CstmrPmtStsRpt>",
                "<SplmtryData><Envlp>" + _aninhado(500) + "</Envlp></SplmtryData></CstmrPmtStsRpt>",
            )
        ),
        # Mesmo pouco fundos, os dados suplementares não são aceites.
        _retorno(
            ("</CstmrPmtStsRpt>", "<SplmtryData><Envlp><a/></Envlp></SplmtryData></CstmrPmtStsRpt>")
        ),
        # Profundidade fora do wildcard.
        _retorno(("<OrgnlMsgId>", _aninhado(40) + "<OrgnlMsgId>")),
    ],
    ids=["splmtry-fundo", "splmtry", "fundo"],
)
def test_a1_profundidade_e_dados_suplementares(conteudo: bytes) -> None:
    _rejeita(lambda: ISO.ler_retorno(conteudo, "BAI"), CodigoErro.ESQUEMA_INVALIDO)


def test_a1_encoding_desconhecido() -> None:
    conteudo = _retorno(("encoding='utf-8'", "encoding='x-nao-existe'"))
    _rejeita(lambda: ISO.ler_retorno(conteudo, "BAI"), CodigoErro.XML_MAL_FORMADO)
    assert not ISO.e_extrato(conteudo)
    assert ISO.lote_do_retorno(conteudo) is None


def test_m1_xml_acima_do_teto(monkeypatch: pytest.MonkeyPatch) -> None:
    from kixi_bank_gateway import formato_iso20022

    conteudo = ISO.gerar_retorno(RETORNO)
    monkeypatch.setattr(formato_iso20022, "TAMANHO_MAX_XML", len(conteudo) - 1)
    _rejeita(lambda: ISO.ler_retorno(conteudo, "BAI"), CodigoErro.FICHEIRO_GRANDE)


GRUPO = "<OrgnlCtrlSum>600000.00</OrgnlCtrlSum></OrgnlGrpInfAndSts>"


def _grupo(estado: str, extra: str = "") -> tuple[str, str]:
    return (
        GRUPO,
        f"<OrgnlCtrlSum>600000.00</OrgnlCtrlSum><GrpSts>{estado}</GrpSts>{extra}"
        "</OrgnlGrpInfAndSts>",
    )


def test_b1_estado_do_grupo_coerente_e_aceite() -> None:
    assert ISO.ler_retorno(_retorno(_grupo("PART")), "BAI") == RETORNO
    so_executadas = replace(RETORNO, registos=(RETORNO.registos[0], RETORNO.registos[2]))
    fim = "<OrgnlCtrlSum>350000.00</OrgnlCtrlSum></OrgnlGrpInfAndSts>"
    conteudo = _retorno(
        (fim, fim.replace("</OrgnlCtrlSum>", "</OrgnlCtrlSum><GrpSts>ACSC</GrpSts>")),
        retorno=so_executadas,
    )
    assert ISO.ler_retorno(conteudo, "BAI") == so_executadas
    detalhe = (
        "<NbOfTxsPerSts><DtldNbOfTxs>2</DtldNbOfTxs><DtldSts>ACSC</DtldSts></NbOfTxsPerSts>"
        "<NbOfTxsPerSts><DtldNbOfTxs>1</DtldNbOfTxs><DtldSts>RJCT</DtldSts></NbOfTxsPerSts>"
    )
    assert ISO.ler_retorno(_retorno(_grupo("PART", detalhe)), "BAI") == RETORNO


@pytest.mark.parametrize(
    ("troca", "codigo"),
    [
        (_grupo("RJCT"), CodigoErro.ESTADO_INVALIDO),  # grupo recusado, instruções executadas
        (_grupo("ACSC"), CodigoErro.ESTADO_INVALIDO),  # há uma recusada
        (_grupo("PDNG"), CodigoErro.ESTADO_INVALIDO),
        (
            (
                "</OrgnlNbOfTxs><OrgnlCtrlSum>600000.00</OrgnlCtrlSum><TxInfAndSts>",
                "</OrgnlNbOfTxs><OrgnlCtrlSum>600000.00</OrgnlCtrlSum><PmtInfSts>RJCT</PmtInfSts>"
                "<TxInfAndSts>",
            ),
            CodigoErro.ESTADO_INVALIDO,
        ),
        (
            _grupo(
                "PART",
                "<NbOfTxsPerSts><DtldNbOfTxs>3</DtldNbOfTxs><DtldSts>ACSC</DtldSts>"
                "</NbOfTxsPerSts>",
            ),
            CodigoErro.REGISTOS_DIVERGENTE,
        ),
        (
            _grupo(
                "PART",
                "<NbOfTxsPerSts><DtldNbOfTxs>1</DtldNbOfTxs><DtldSts>PDNG</DtldSts>"
                "</NbOfTxsPerSts>",
            ),
            CodigoErro.ESTADO_INVALIDO,
        ),
    ],
)
def test_b1_estado_do_grupo_incoerente(troca: tuple[str, str], codigo: CodigoErro) -> None:
    _rejeita(lambda: ISO.ler_retorno(_retorno(troca), "BAI"), codigo)


def test_b4_identificadores_com_espacos_sao_recusados() -> None:
    conteudo = _retorno(("<OrgnlEndToEndId>KXAB12C3<", "<OrgnlEndToEndId>  KXAB12C3  <"))
    _rejeita(lambda: ISO.ler_retorno(conteudo, "BAI"), CodigoErro.REFERENCIA_INVALIDA)
