"""Regras das notificações (RF-NOT-01 a 03, Lei 22/11): preferências, silêncio noturno,
novas tentativas, minimização e composição do texto. Sem BD."""

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from kixi.modules.notificacoes.canais import assunto_seguro
from kixi.modules.notificacoes.domain import (
    CATEGORIAS_OBRIGATORIAS,
    MODELOS,
    Canal,
    Categoria,
    DadosInvalidos,
    Preferencias,
    canais_a_usar,
    compor,
    espera,
    fora_do_silencio,
    validar_dados,
)
from kixi.modules.parametros.service import parametros_notificacoes

LUANDA = ZoneInfo("Africa/Luanda")
SEM_SMS = Preferencias(sms_debitos_recebimentos=False)
COM_ALERTAS = Preferencias(novas_kixikilas=True)


# --- RF-NOT-03: preferências -------------------------------------------------------------------


def test_opt_in_desligado_por_omissao_suprime_o_aviso_opcional() -> None:
    publicada = MODELOS["kixikila_publicada"]
    assert canais_a_usar(publicada, Preferencias()) == ()
    assert canais_a_usar(publicada, COM_ALERTAS) == (Canal.PUSH, Canal.INAPP)


def test_sms_desligado_tira_so_o_sms_do_debito_e_do_recebimento() -> None:
    for nome in ("aviso_debito", "pagamento_recebido"):
        canais = canais_a_usar(MODELOS[nome], SEM_SMS)
        assert Canal.SMS not in canais
        assert {Canal.EMAIL, Canal.INAPP} <= set(canais)  # continuam por e-mail e na app


@pytest.mark.parametrize("nome", ["kixikila_cancelada", "sorteio_feito", "contribuicao_em_falta"])
def test_obrigatorio_nunca_se_desliga(nome: str) -> None:
    modelo = MODELOS[nome]
    assert modelo.categoria in CATEGORIAS_OBRIGATORIAS
    assert canais_a_usar(modelo, SEM_SMS) == modelo.canais
    assert Canal.SMS in canais_a_usar(modelo, Preferencias(False, False))


def test_obrigatoria_de_quem_chama_vence_o_opt_in() -> None:
    publicada = MODELOS["kixikila_publicada"]
    assert canais_a_usar(publicada, Preferencias(), obrigatoria=True) == publicada.canais


def test_categorias_obrigatorias_sao_as_dos_requisitos() -> None:
    assert {c.value for c in CATEGORIAS_OBRIGATORIAS} == {
        "seguranca",
        "debito",
        "mandato",
        "falha",
        "cancelamento",
    }


# --- Silêncio noturno --------------------------------------------------------------------------


def _silencio(instante: datetime, canal: Canal, categoria: Categoria) -> datetime:
    p = parametros_notificacoes()
    return fora_do_silencio(
        instante,
        canal,
        categoria,
        fuso="Africa/Luanda",
        inicio_hora=p.silencio_inicio_hora,
        fim_hora=p.silencio_fim_hora,
    )


@pytest.mark.parametrize(
    ("hora", "esperado"),
    [
        (datetime(2026, 12, 1, 22, 30, tzinfo=LUANDA), datetime(2026, 12, 2, 8, tzinfo=LUANDA)),
        (datetime(2026, 12, 1, 21, 0, tzinfo=LUANDA), datetime(2026, 12, 2, 8, tzinfo=LUANDA)),
        (datetime(2026, 12, 2, 3, 0, tzinfo=LUANDA), datetime(2026, 12, 2, 8, tzinfo=LUANDA)),
        (datetime(2026, 12, 2, 7, 59, tzinfo=LUANDA), datetime(2026, 12, 2, 8, tzinfo=LUANDA)),
    ],
)
def test_sms_a_noite_fica_para_as_8h(hora: datetime, esperado: datetime) -> None:
    assert _silencio(hora, Canal.SMS, Categoria.DEBITO) == esperado


def test_sms_de_dia_sai_logo_e_conta_o_fuso_de_angola() -> None:
    dia = datetime(2026, 12, 1, 8, 0, tzinfo=LUANDA)
    assert _silencio(dia, Canal.SMS, Categoria.DEBITO) == dia
    # 20:30 UTC são 21:30 em Luanda: já é noite.
    utc = datetime(2026, 12, 1, 20, 30, tzinfo=UTC)
    assert _silencio(utc, Canal.SMS, Categoria.ATIVACAO) == datetime(2026, 12, 2, 8, tzinfo=LUANDA)


def test_seguranca_e_outros_canais_nao_esperam() -> None:
    noite = datetime(2026, 12, 1, 23, 0, tzinfo=LUANDA)
    assert _silencio(noite, Canal.SMS, Categoria.SEGURANCA) == noite
    for canal in (Canal.EMAIL, Canal.PUSH, Canal.INAPP):
        assert _silencio(noite, canal, Categoria.DEBITO) == noite


# --- Novas tentativas --------------------------------------------------------------------------


def test_espera_exponencial_com_teto() -> None:
    assert [espera(n, 60, 3600).total_seconds() for n in range(1, 8)] == [
        60,
        120,
        240,
        480,
        960,
        1920,
        3600,
    ]
    assert parametros_notificacoes().max_tentativas == 5


# --- Minimização (Lei 22/11) -------------------------------------------------------------------


def test_so_os_campos_do_modelo() -> None:
    with pytest.raises(DadosInvalidos):
        validar_dados(MODELOS["candidatura_aprovada"], {"referencia": "K-1045", "nome": "Joana"})


@pytest.mark.parametrize(
    "valor",
    [
        "923 456 789",  # telefone
        "004718263LA032",  # BI
        "AO06 0040 0000 1234 5678 9010 1",  # conta
        "joana@exemplo.ao",
        "https://phishing.example",
    ],
)
def test_recusa_o_que_parece_dado_pessoal(valor: str) -> None:
    with pytest.raises(DadosInvalidos):
        validar_dados(MODELOS["candidatura_aprovada"], {"banco": valor})


def test_normaliza_ids_datas_e_valores() -> None:
    k = uuid.uuid4()
    limpos = validar_dados(
        MODELOS["aviso_debito"],
        {
            "referencia": "K-1041",
            "kixikila_id": k,
            "valor": 15_000_000,
            "data": date(2026, 11, 18),
            "numero": 4,
            "total": 6,
        },
    )
    assert limpos == {
        "referencia": "K-1041",
        "kixikila_id": str(k),
        "valor": 15_000_000,
        "data": "2026-11-18",
        "numero": 4,
        "total": 6,
    }
    with pytest.raises(ValueError, match="badly formed"):
        validar_dados(MODELOS["aviso_debito"], {"kixikila_id": "nao-e-um-uuid"})


# --- Composição --------------------------------------------------------------------------------

_DADOS = {
    "referencia": "K-1041",
    "banco": "BAI",
    "kixikila_id": str(uuid.uuid4()),
    "participacao_id": str(uuid.uuid4()),
    "ciclo_id": str(uuid.uuid4()),
    "conta_id": str(uuid.uuid4()),
    "validacao_id": str(uuid.uuid4()),
    "excecao_id": str(uuid.uuid4()),
    "ficheiro_id": str(uuid.uuid4()),
    "taxa_id": str(uuid.uuid4()),
    "lote_id": str(uuid.uuid4()),
    "valor": 15_000_000,
    "comissao": 500_000,
    "data": "2026-11-18",
    "mandatos_ate": "2026-11-05",
    "posicao": 3,
    "numero": 4,
    "total": 6,
    "ano": 2026,
    "nivel": "secundario",
    "tipo": "contribuicao_em_falta",
    "erro": "assinatura_invalida",
}


@pytest.mark.parametrize("nome", sorted(MODELOS))
def test_todos_os_modelos_compoem_em_todos_os_canais(nome: str) -> None:
    modelo = MODELOS[nome]
    dados = {k: v for k, v in _DADOS.items() if k in modelo.campos}
    for canal in modelo.canais:
        texto = compor(nome, canal, dados, {"conta": "0040 •••• 8901", "url": "https://x/1"})
        assert texto.titulo and texto.corpo
        for termo in ("rendimento", "desempenho", "juro"):  # regra 9
            assert termo not in (texto.titulo + texto.corpo).lower()


@pytest.mark.parametrize("nome", sorted(n for n, m in MODELOS.items() if Canal.PUSH in m.canais))
def test_push_sem_valores_nem_contas(nome: str) -> None:
    texto = compor(nome, Canal.PUSH, _DADOS, {"conta": "0040 •••• 8901"})
    conteudo = texto.titulo + texto.corpo
    assert "Kz" not in conteudo and "••••" not in conteudo
    assert not re.search(r"\d{3}", conteudo.replace("K-1041", ""))


def test_textos_do_ecra_15() -> None:
    debito = compor("aviso_debito", Canal.INAPP, _DADOS, {"conta": "0040 •••• 8901"})
    assert debito.titulo == "Débito de 150.000,00 Kz a 18/11/2026"
    assert debito.corpo == "K-1041 · ciclo 4 de 6 · conta 0040 •••• 8901"
    sorteio = compor("sorteio_feito", Canal.INAPP, _DADOS)
    assert sorteio.titulo == "Sorteio feito: posição 3 na K-1041"
    assert sorteio.corpo.startswith("Recebes a 18/11/2026. Assina o mandato para ativar")
    sms = compor("validacao_aprovada", Canal.SMS, _DADOS)
    assert sms.corpo.startswith("Kixi Capital: o BAI validou a tua conta")
    # O SMS do débito não leva a conta nem o valor, só a referência e a data.
    sms_debito = compor("aviso_debito", Canal.SMS, _DADOS, {"conta": "0040 •••• 8901"}).corpo
    assert sms_debito == "Kixi Capital: débito da K-1041 a 18/11/2026. Vê o valor na app."


@pytest.mark.parametrize("nome", sorted(n for n, m in MODELOS.items() if Canal.SMS in m.canais))
def test_sms_sem_valores_nem_contas(nome: str) -> None:
    """B7 (revisão S5; a confirmar com o DPO): o SMS segue a regra do push. Os valores
    ficam na caixa e no e-mail."""
    texto = compor(nome, Canal.SMS, _DADOS, {"conta": "0040 •••• 8901"}).corpo
    assert texto.startswith("Kixi Capital: ")
    assert "Kz" not in texto and "••••" not in texto
    assert "150.000" not in texto and "5.000" not in texto


def test_caixa_e_email_mantem_os_valores() -> None:
    for canal in (Canal.INAPP, Canal.EMAIL):
        assert "150.000,00 Kz" in compor("aviso_debito", canal, _DADOS).titulo


@pytest.mark.parametrize("valor", ["BAI\r\nBcc: x", "BAI\n", "BAI\x00", "BAI‮IAB", "BAI​"])
def test_recusa_caracteres_de_controlo(valor: str) -> None:
    """B6: nenhum CR/LF nem bidi entra nos parâmetros (e daí num cabeçalho do e-mail)."""
    with pytest.raises(DadosInvalidos):
        validar_dados(MODELOS["candidatura_aprovada"], {"banco": valor})


def test_assunto_sem_quebras_de_linha() -> None:
    assert assunto_seguro("Olá\r\nBcc: alguem\x00") == "Olá Bcc: alguem"
    assert len(assunto_seguro("x" * 500)) == 200


def test_aviso_a_operadores_so_com_id_e_ligacao() -> None:
    texto = compor("excecao_aberta", Canal.EMAIL, _DADOS, {"url": "https://backoffice/excecoes/1"})
    assert _DADOS["excecao_id"] in texto.corpo and "https://backoffice/excecoes/1" in texto.corpo
    assert MODELOS["excecao_aberta"].para_operadores
    assert MODELOS["excecao_aberta"].canais == (Canal.EMAIL,)


def test_parametros_por_omissao() -> None:
    p = parametros_notificacoes()
    assert (p.silencio_inicio_hora, p.silencio_fim_hora) == (21, 8)
    assert p.aviso_debito_dias == 3 and p.retencao_meses == 12
    assert timedelta(seconds=p.espera_base_segundos) == timedelta(minutes=1)
