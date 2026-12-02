"""Regras das notificações (RF-NOT-01 a 03, Lei 22/11). Puras: sem FastAPI, SQLAlchemy nem
Celery (`lint-imports`).

- **Catálogo** (`MODELOS`): cada evento tem uma categoria, os canais e os parâmetros que
  pode guardar. Na BD fica só o modelo, ids e parâmetros não pessoais (`validar_dados`); o
  texto compõe-se no envio (`compor`), com o que vier de fora (ex.: a conta mascarada).
- **Preferências** (ecrã 16, RF-NOT-03): `canais_a_usar`. Os avisos obrigatórios nunca se
  desligam; do aviso de débito e do recebimento só se desliga o SMS.
- **Silêncio noturno**: `fora_do_silencio`. **Novas tentativas**: `espera`.
"""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from kixi.core.money import formatar_kz


class Canal(StrEnum):
    SMS = "sms"
    EMAIL = "email"
    PUSH = "push"  # app móvel; o push na web fica fora do MVP
    INAPP = "inapp"  # a caixa do ecrã 15 (app e web)


class Categoria(StrEnum):
    SEGURANCA = "seguranca"
    DEBITO = "debito"  # aviso prévio do débito
    RECEBIMENTO = "recebimento"
    VALIDACAO = "validacao"
    CANDIDATURA = "candidatura"
    MANDATO = "mandato"  # sorteio feito: assinar o mandato
    ATIVACAO = "ativacao"
    FALHA = "falha"  # falhas e suspensão
    CANCELAMENTO = "cancelamento"
    TAXA = "taxa"
    MERCADO = "mercado"  # alertas de novas kixikilas (opt-in)
    OPERACAO = "operacao"  # avisos aos operadores (exceções da CLKC, ficheiro inválido)


# Os avisos que o participante não pode desligar (RF-NOT-03).
CATEGORIAS_OBRIGATORIAS = frozenset(
    {
        Categoria.SEGURANCA,
        Categoria.DEBITO,
        Categoria.MANDATO,
        Categoria.FALHA,
        Categoria.CANCELAMENTO,
    }
)
# Destes, só se pode desligar o canal SMS; continuam por e-mail e na app (ecrã 16).
CATEGORIAS_SMS_DESLIGAVEL = frozenset({Categoria.DEBITO, Categoria.RECEBIMENTO})
# Só com a preferência ligada (desligada por omissão).
CATEGORIAS_OPT_IN = frozenset({Categoria.MERCADO})


@dataclass(frozen=True, slots=True)
class Preferencias:
    """Ecrã 16. Por omissão: SMS dos débitos e recebimentos ligado; novas kixikilas
    desligado (opt-in)."""

    sms_debitos_recebimentos: bool = True
    novas_kixikilas: bool = False


_TODOS = (Canal.SMS, Canal.EMAIL, Canal.PUSH, Canal.INAPP)
_SEM_SMS = (Canal.EMAIL, Canal.PUSH, Canal.INAPP)
_IDS_KIXIKILA = frozenset({"kixikila_id", "participacao_id"})


@dataclass(frozen=True, slots=True)
class Modelo:
    nome: str
    categoria: Categoria
    canais: tuple[Canal, ...]
    campos: frozenset[str]  # os parâmetros que pode guardar (não pessoais)
    para_operadores: bool = False


def _modelo(
    nome: str,
    categoria: Categoria,
    campos: set[str],
    canais: tuple[Canal, ...] = _TODOS,
    para_operadores: bool = False,
) -> Modelo:
    return Modelo(nome, categoria, canais, frozenset(campos), para_operadores)


_KIXIKILA = {"referencia", *_IDS_KIXIKILA}

MODELOS: dict[str, Modelo] = {
    m.nome: m
    for m in (
        # RF-ONB-05 (substitui o SMS provisório do S1) e RF-ONB-04.
        _modelo("validacao_aprovada", Categoria.VALIDACAO, {"banco", "validacao_id"}),
        _modelo("validacao_rejeitada", Categoria.VALIDACAO, {"banco", "validacao_id"}),
        _modelo("revalidacao_pedida", Categoria.VALIDACAO, {"banco", "validacao_id"}, _SEM_SMS),
        # RF-NOT-01: resultado da candidatura.
        _modelo("candidatura_aprovada", Categoria.CANDIDATURA, {"banco", *_KIXIKILA}),
        _modelo("candidatura_rejeitada", Categoria.CANDIDATURA, {"banco", *_KIXIKILA}),
        _modelo("candidatura_expirada", Categoria.CANDIDATURA, _KIXIKILA),
        # RF-ORD-01 e RF-CAN-07: sorteio feito, assinar o mandato.
        _modelo(
            "sorteio_feito",
            Categoria.MANDATO,
            {"posicao", "data", "mandatos_ate", *_KIXIKILA},
        ),
        # RF-NOT-01: ativação.
        _modelo("kixikila_ativa", Categoria.ATIVACAO, {"data", *_KIXIKILA}),
        # RF-MKT-06: cancelamento.
        _modelo("kixikila_cancelada", Categoria.CANCELAMENTO, _KIXIKILA),
        # RF-NOT-01: 3 dias antes da contribuição.
        _modelo(
            "aviso_debito",
            Categoria.DEBITO,
            {"valor", "data", "numero", "total", "ciclo_id", "conta_id", *_KIXIKILA},
        ),
        # Opt-in (ecrã 16).
        _modelo(
            "kixikila_publicada",
            Categoria.MERCADO,
            {"referencia", "kixikila_id", "nivel", "valor"},
            (Canal.PUSH, Canal.INAPP),
        ),
        # CLKC e taxa anual: ligados pelo agente da liquidação (catálogo já pronto).
        _modelo(
            "pagamento_recebido",
            Categoria.RECEBIMENTO,
            {"valor", "comissao", "data", "ciclo_id", *_KIXIKILA},
        ),
        _modelo(
            "contribuicao_em_falta",
            Categoria.FALHA,
            {"valor", "data", "ciclo_id", *_KIXIKILA},
        ),
        _modelo("kixikila_suspensa", Categoria.FALHA, {"ciclo_id", *_KIXIKILA}),
        # RF-FAT-01: a taxa venceu e vai no próximo débito da kixikila (aviso de débito).
        _modelo("taxa_anual_a_debitar", Categoria.DEBITO, {"valor", "ano", "taxa_id"}),
        _modelo("taxa_anual_cobrada", Categoria.TAXA, {"valor", "ano", "data", "taxa_id"}),
        _modelo("taxa_anual_falhou", Categoria.FALHA, {"valor", "ano", "taxa_id"}),
        # Avisos aos operadores: só e-mail, com o id e a ligação ao portal.
        _modelo(
            "excecao_aberta",
            Categoria.OPERACAO,
            {"tipo", "excecao_id", "ciclo_id", "lote_id"},
            (Canal.EMAIL,),
            para_operadores=True,
        ),
        _modelo(
            "ficheiro_invalido",
            Categoria.OPERACAO,
            {"ficheiro_id", "erro", "excecao_id"},
            (Canal.EMAIL,),
            para_operadores=True,
        ),
    )
}


class DadosInvalidos(ValueError):
    """Parâmetros que não são do modelo ou que parecem dados pessoais."""


# 9 ou mais algarismos seguidos (BI, NIF, conta, telefone), e-mails e ligações.
_PESSOAL = re.compile(r"\d(?:[\s.\-/]?\d){8,}|@|https?:|www\.", re.IGNORECASE)
# Controlo (inclui CR/LF) e direção do texto (bidi): nunca num texto guardado.
_CONTROLO = re.compile("[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_TEXTO_LIVRE_MAX = 120

Valor = str | int | bool


def validar_dados(modelo: Modelo, dados: Mapping[str, object]) -> dict[str, Valor]:
    """Minimização (Lei 22/11): só os campos do modelo; ids como UUID; datas em ISO;
    valores em cêntimos (int); textos curtos e sem nada que pareça um dado pessoal. Lança
    `DadosInvalidos`."""
    extra = set(dados) - modelo.campos
    if extra:
        raise DadosInvalidos(f"campos fora do modelo {modelo.nome}: {sorted(extra)}")
    limpos: dict[str, Valor] = {}
    for chave, valor in dados.items():
        if valor is None:
            continue
        if chave.endswith("_id"):
            limpos[chave] = str(uuid.UUID(str(valor)))
        elif isinstance(valor, (bool, int)):
            limpos[chave] = valor
        elif isinstance(valor, (date, datetime)):
            limpos[chave] = (valor.date() if isinstance(valor, datetime) else valor).isoformat()
        elif isinstance(valor, str):
            texto = valor.strip(" ")
            if _CONTROLO.search(texto):  # B6: nem CR/LF (cabeçalhos do e-mail) nem bidi
                raise DadosInvalidos(f"o campo {chave} tem caracteres de controlo")
            if len(texto) > _TEXTO_LIVRE_MAX or _PESSOAL.search(texto):
                raise DadosInvalidos(f"o campo {chave} parece ter dados pessoais")
            limpos[chave] = texto
        else:
            raise DadosInvalidos(f"tipo não permitido em {chave}")
    return limpos


def canais_a_usar(
    modelo: Modelo, preferencias: Preferencias, obrigatoria: bool = False
) -> tuple[Canal, ...]:
    """RF-NOT-03. Um aviso obrigatório (pela categoria ou porque quem chama o diz) vai
    sempre; o opt-in só com a preferência ligada. O SMS do débito e do recebimento pode
    desligar-se (continuam por e-mail e na app)."""
    obrigatorio = obrigatoria or modelo.categoria in CATEGORIAS_OBRIGATORIAS
    if (
        modelo.categoria in CATEGORIAS_OPT_IN
        and not obrigatorio
        and not preferencias.novas_kixikilas
    ):
        return ()
    canais = modelo.canais
    if modelo.categoria in CATEGORIAS_SMS_DESLIGAVEL and not preferencias.sms_debitos_recebimentos:
        canais = tuple(c for c in canais if c is not Canal.SMS)
    return canais


def fora_do_silencio(
    instante: datetime,
    canal: Canal,
    categoria: Categoria,
    *,
    fuso: str,
    inicio_hora: int,
    fim_hora: int,
) -> datetime:
    """Sem SMS das `inicio_hora` às `fim_hora` (hora de Angola), exceto os de segurança (o
    OTP nem passa por aqui: é enviado logo pela identidade). Um SMS dentro do intervalo
    fica para as `fim_hora` seguintes. Devolve o instante (com fuso) a partir do qual pode
    sair."""
    if canal is not Canal.SMS or categoria is Categoria.SEGURANCA:
        return instante
    local = instante.astimezone(ZoneInfo(fuso))
    hora = local.hour
    noturno = (
        (hora >= inicio_hora or hora < fim_hora)
        if inicio_hora > fim_hora
        else inicio_hora <= hora < fim_hora
    )
    if not noturno:
        return instante
    alvo = local.replace(hour=fim_hora, minute=0, second=0, microsecond=0)
    if alvo <= local:
        alvo += timedelta(days=1)
    return alvo


def espera(tentativas: int, base_segundos: int, max_segundos: int) -> timedelta:
    """Backoff exponencial depois da tentativa n.º `tentativas` (1, 2, ...)."""
    return timedelta(seconds=min(base_segundos * 2 ** max(tentativas - 1, 0), max_segundos))


# --- Composição do texto (no envio e na leitura da caixa) -------------------------------------


@dataclass(frozen=True, slots=True)
class Texto:
    titulo: str  # título na caixa e no push; assunto do e-mail
    corpo: str  # detalhe na caixa; texto do SMS e do e-mail; corpo do push


def _data(valor: object) -> str:
    try:
        return date.fromisoformat(str(valor)).strftime("%d/%m/%Y")
    except ValueError:
        return ""


def _kz(valor: object) -> str:
    return formatar_kz(int(valor)) if isinstance(valor, int) else ""


def _caixa(nome: str, d: Mapping[str, Valor], x: Mapping[str, str]) -> Texto:
    """O texto da caixa (ecrã 15): é a base do e-mail. Pode ter valores (é a app do
    próprio); a conta só mascarada."""
    ref = str(d.get("referencia", ""))
    banco = str(d.get("banco", "o banco"))
    match nome:
        case "validacao_aprovada":
            return Texto(f"Conta validada pelo {banco}", "Já podes candidatar-te às kixikilas.")
        case "validacao_rejeitada":
            return Texto(f"O {banco} não validou a tua conta", "Vê o motivo no teu perfil.")
        case "revalidacao_pedida":
            return Texto(
                f"O {banco} vai renovar a validação da tua conta",
                "Avisamos-te quando houver resposta.",
            )
        case "candidatura_aprovada":
            return Texto(f"O {banco} aprovou a tua candidatura", f"{ref}. A seguir: o sorteio.")
        case "candidatura_rejeitada":
            return Texto(f"O {banco} não aprovou a tua candidatura", f"{ref}. Vê o motivo na app.")
        case "candidatura_expirada":
            return Texto(
                f"A candidatura à {ref} expirou",
                "O banco não respondeu no prazo. A vaga e a capacidade foram libertadas.",
            )
        case "sorteio_feito":
            prazo = _data(d.get("mandatos_ate"))
            return Texto(
                f"Sorteio feito: posição {d.get('posicao')} na {ref}",
                f"Recebes a {_data(d.get('data'))}. Assina o mandato para ativar"
                + (f" (até {prazo})." if prazo else "."),
            )
        case "kixikila_ativa":
            return Texto(
                f"A {ref} está ativa",
                f"Todos assinaram o mandato. O primeiro débito é a {_data(d.get('data'))}.",
            )
        case "kixikila_cancelada":
            return Texto(
                f"A {ref} foi cancelada",
                "A tua candidatura terminou e a capacidade reservada foi libertada.",
            )
        case "aviso_debito":
            conta = x.get("conta")
            return Texto(
                f"Débito de {_kz(d.get('valor'))} a {_data(d.get('data'))}",
                f"{ref} · ciclo {d.get('numero')} de {d.get('total')}"
                + (f" · conta {conta}" if conta else ""),
            )
        case "kixikila_publicada":
            return Texto(f"Nova kixikila no mercado: {ref}", f"{_kz(d.get('valor'))} por mês.")
        case "pagamento_recebido":
            return Texto(
                f"Recebeste {_kz(d.get('valor'))}",
                f"{ref} · {_data(d.get('data'))} · comissão {_kz(d.get('comissao'))}",
            )
        case "contribuicao_em_falta":
            return Texto(
                f"A contribuição da {ref} não foi cobrada",
                "Fala com o teu banco. O pagamento do grupo deste mês fica suspenso.",
            )
        case "kixikila_suspensa":
            return Texto(
                f"A {ref} está suspensa",
                "Falta uma contribuição deste ciclo. Retoma quando o valor chegar.",
            )
        case "taxa_anual_a_debitar":
            return Texto(
                f"Taxa anual {d.get('ano')}: {_kz(d.get('valor'))}",
                "Vai ser debitada com o próximo débito da tua kixikila (IVA incluído).",
            )
        case "taxa_anual_cobrada":
            return Texto(
                f"Taxa anual {d.get('ano')} cobrada: {_kz(d.get('valor'))}", _data(d.get("data"))
            )
        case "taxa_anual_falhou":
            return Texto(
                f"Não foi possível cobrar a taxa anual {d.get('ano')}",
                "Até ser paga, não podes fazer novas candidaturas.",
            )
        case "excecao_aberta":
            return Texto(
                f"Kixi Capital: exceção {d.get('tipo')}",
                f"Exceção {d.get('excecao_id')} aberta. Detalhe no portal: {x.get('url', '')}",
            )
        case "ficheiro_invalido":
            return Texto(
                "Kixi Capital: ficheiro bancário rejeitado",
                f"Ficheiro {d.get('ficheiro_id')} rejeitado ({d.get('erro')}). "
                f"Detalhe no portal: {x.get('url', '')}",
            )
    return Texto("Kixi Capital", "Tens uma notificação nova na app.")


def _push(nome: str, d: Mapping[str, Valor]) -> Texto:
    """Push (RF-NOT-02): aparece no ecrã bloqueado, por isso vai sem valores nem contas.
    Só a referência da kixikila e o que fazer."""
    ref = str(d.get("referencia", "")).strip()
    titulos = {
        "validacao_aprovada": "A tua conta foi validada",
        "validacao_rejeitada": "Há uma resposta sobre a tua validação",
        "revalidacao_pedida": "A tua validação vai ser renovada",
        "candidatura_aprovada": f"Candidatura aprovada · {ref}",
        "candidatura_rejeitada": f"Há uma resposta sobre a {ref}",
        "candidatura_expirada": f"A candidatura à {ref} expirou",
        "sorteio_feito": f"Sorteio feito na {ref}",
        "kixikila_ativa": f"A {ref} está ativa",
        "kixikila_cancelada": f"A {ref} foi cancelada",
        "aviso_debito": f"Débito da {ref} daqui a poucos dias",
        "kixikila_publicada": "Há uma kixikila nova no mercado",
        "pagamento_recebido": f"Recebimento da {ref}",
        "contribuicao_em_falta": f"Contribuição em falta na {ref}",
        "kixikila_suspensa": f"A {ref} está suspensa",
        "taxa_anual_a_debitar": "Taxa anual a debitar",
        "taxa_anual_cobrada": "Taxa anual cobrada",
        "taxa_anual_falhou": "Taxa anual por pagar",
    }
    return Texto(titulos.get(nome, "Kixi Capital"), "Abre a app para ver o detalhe.")


def _sms(nome: str, d: Mapping[str, Valor]) -> Texto:
    """SMS: a mesma regra do push (revisão S5, B7; a confirmar com o DPO): fica no ecrã
    bloqueado e no fornecedor de SMS, por isso vai sem valores nem contas, e sem motivos
    (o motivo da rejeição pode ter dados do cliente). Os valores estão na app e no e-mail."""
    banco = str(d.get("banco", "o banco"))
    match nome:
        case "validacao_aprovada":
            texto = (
                f"o {banco} validou a tua conta. Já te podes candidatar às kixikilas no mercado."
            )
        case "validacao_rejeitada":
            texto = f"o {banco} não validou a tua conta. Vê o motivo na app."
        case "aviso_debito":
            texto = f"débito da {d.get('referencia')} a {_data(d.get('data'))}. Vê o valor na app."
        case _:
            push = _push(nome, d)
            texto = f"{push.titulo}. {push.corpo}"
    return Texto("Kixi Capital", f"Kixi Capital: {texto}")


def compor(
    nome: str, canal: Canal, dados: Mapping[str, Valor], extra: Mapping[str, str] | None = None
) -> Texto:
    """O texto de um modelo num canal. `extra` traz o que se vai buscar no envio e nunca
    se guarda (ex.: `conta` mascarada, `url` do portal)."""
    extra = extra or {}
    caixa = _caixa(nome, dados, extra)
    if canal is Canal.PUSH:
        return _push(nome, dados)
    if canal is Canal.SMS:
        return _sms(nome, dados)
    if canal is Canal.EMAIL and not MODELOS.get(nome, _DESCONHECIDO).para_operadores:
        return Texto(
            caixa.titulo,
            f"{caixa.titulo}\n\n{caixa.corpo}\n\nVê o detalhe na app Kixi Capital.\n"
            "Podes escolher que avisos recebes no teu perfil.",
        )
    return caixa


_DESCONHECIDO = Modelo("desconhecido", Categoria.OPERACAO, (), frozenset())
