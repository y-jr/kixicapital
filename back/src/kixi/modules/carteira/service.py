"""Interface pública do módulo carteira.

Carteira e movimentos do participante (RF-CAR-01 a 03, ecrãs 11 e 20).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Só leitura e sem tabelas próprias: junta o que os serviços das candidaturas, do mercado,
da liquidação, da faturação, do onboarding e da elegibilidade já sabem. Tudo filtrado pelo
próprio participante (as participações dele, as contribuições de que é dono, as taxas
dele): nunca há um id vindo do pedido (IDOR).

Posicionamento (regra 9): poupança coletiva rotativa. Os números são o que se contribuiu e
o que se recebeu, nunca "rendimento" nem "desempenho".
"""

import base64
import binascii
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.excecoes import ErroNegocio
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.elegibilidade.service import capacidade_por_nivel
from kixi.modules.faturacao import service as faturacao
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import NivelMercado

__all__ = [
    "Carteira",
    "Movimento",
    "PaginaMovimentos",
    "Proximo",
    "TipoMovimento",
    "carteira",
    "movimentos",
]

TipoMovimento = Literal["todos", "contribuicoes", "recebimentos", "taxas"]
_POR_PAGINA = 30
# Estados das taxas que ainda vão ser debitadas (faturacao.EstadoTaxa).
_TAXA_POR_COBRAR = ("pendente", "falhou")


@dataclass(frozen=True, slots=True)
class Proximo:
    """Um débito ou recebimento previsto (ecrã 20, "Próximos movimentos")."""

    tipo: Literal["debito", "recebimento", "taxa"]
    data: date  # débito: D−5; recebimento: D0; taxa: vencimento
    valor: int  # cêntimos; recebimento já sem a comissão
    referencia: str | None  # K-1041
    kixikila_id: uuid.UUID | None
    ciclo: int | None
    ciclos: int | None
    posicao: int | None
    condicional: bool  # só acontece se todos assinarem o mandato (ordem definida)


@dataclass(frozen=True, slots=True)
class Carteira:
    comprometido_mes: int  # G das participações ativas (ecrã 11)
    reservado_em_analise: int  # o resto de G: em análise, aprovadas, mandato por ativar
    salario_validado: int
    capacidade_disponivel: int  # min(L) × S − G (o maior que ainda cabe, regra 6.3)
    disponivel_por_nivel: dict[NivelMercado, int]
    total_contribuido: int
    total_recebido: int  # cabeças líquidas recebidas
    proximo_debito: Proximo | None
    proximo_recebimento: Proximo | None


@dataclass(frozen=True, slots=True)
class Movimento:
    id: str  # "<tipo>:<id>"; estável, serve de cursor
    tipo: Literal["contribuicao", "recebimento", "taxa"]
    data: date
    valor: int  # cêntimos: negativo sai da conta, positivo entra
    descricao: str  # "Contribuição K-1041", "Recebimento K-0987", "Taxa anual 2026"
    referencia: str | None
    kixikila_id: uuid.UUID | None
    banco: str | None  # o banco do participante nessa kixikila
    ciclo: int | None
    ciclos: int | None
    cabeca: int | None  # recebimento: contribuição × participantes
    comissao: int | None  # recebimento: descontada da cabeça (regra 6.1)


@dataclass(frozen=True, slots=True)
class PaginaMovimentos:
    itens: list[Movimento]
    proximo_cursor: str | None
    proximos: list[Proximo]  # só na primeira página


_PARTICIPA = ("ativa", "mandato_aceite", "aprovada")


async def _proximos(session: AsyncSession, utilizador_id: uuid.UUID) -> list[Proximo]:
    """Os débitos ainda por fazer e os recebimentos por receber, das participações ativas
    e das que já têm a ordem (estas, condicionais ao mandato)."""
    hoje = mercado.hoje()
    participacoes = [
        p
        for p in await candidaturas.minhas_participacoes(session, utilizador_id)
        if p.estado in _PARTICIPA and p.posicao is not None
    ]
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    ciclos = await liquidacao.ciclos_das_kixikilas(session, set(kixikilas))
    proximos = []
    for p in participacoes:
        k = kixikilas[p.kixikila_id]
        if k.estado not in ("ordem_definida", "ativa", "suspensa"):
            continue
        condicional = k.estado == "ordem_definida"
        for c in ciclos.get(k.id, []):
            if c.estado == "agendado" and c.data_instrucao >= hoje:
                proximos.append(
                    Proximo(
                        "debito",
                        c.data_instrucao,
                        k.contribuicao_mensal,
                        k.referencia,
                        k.id,
                        c.numero,
                        k.participantes,
                        p.posicao,
                        condicional,
                    )
                )
            if c.beneficiario_id == p.id and c.estado not in ("fechado", "cancelado"):
                proximos.append(
                    Proximo(
                        "recebimento",
                        c.data_liquidacao,
                        liquidacao.liquido_do_beneficiario(k.contribuicao_mensal, k.participantes),
                        k.referencia,
                        k.id,
                        c.numero,
                        k.participantes,
                        p.posicao,
                        condicional,
                    )
                )
    for t in await faturacao.taxas_do_utilizador(session, utilizador_id):
        if t.estado in _TAXA_POR_COBRAR:
            proximos.append(
                Proximo("taxa", t.vence_em, t.valor, None, None, None, None, None, False)
            )
    return sorted(proximos, key=lambda x: (x.data, x.tipo != "recebimento", x.referencia or ""))


async def carteira(session: AsyncSession, utilizador_id: uuid.UUID) -> Carteira:
    """Ecrãs 11 e 20 (RF-CAR-01, 03)."""
    participacoes = await candidaturas.minhas_participacoes(session, utilizador_id)
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    compromisso = await candidaturas.compromisso_global(session, utilizador_id)
    comprometido = sum(
        kixikilas[p.kixikila_id].contribuicao_mensal for p in participacoes if p.estado == "ativa"
    )
    salario = await onboarding.salario_validado_vigente(session, utilizador_id) or 0
    por_nivel = (
        {
            n: max(int(c) - compromisso.total, 0)
            for n, c in capacidade_por_nivel(salario, compromisso.niveis).items()
        }
        if salario
        else {}
    )
    contribuicoes = await liquidacao.contribuicoes_creditadas(session, utilizador_id)
    recebimentos = await liquidacao.pagamentos_confirmados(session, [p.id for p in participacoes])
    proximos = [x for x in await _proximos(session, utilizador_id) if not x.condicional]
    return Carteira(
        comprometido_mes=comprometido,
        reservado_em_analise=max(compromisso.total - comprometido, 0),
        salario_validado=salario,
        capacidade_disponivel=max(por_nivel.values(), default=0),
        disponivel_por_nivel=por_nivel,
        total_contribuido=sum(c.valor for c in contribuicoes),
        total_recebido=sum(r.valor for r in recebimentos),
        proximo_debito=next((x for x in proximos if x.tipo == "debito"), None),
        proximo_recebimento=next((x for x in proximos if x.tipo == "recebimento"), None),
    )


def _cursor(movimento: Movimento) -> str:
    return base64.urlsafe_b64encode(
        f"{movimento.data.isoformat()}|{movimento.id}".encode()
    ).decode()


def _ler_cursor(cursor: str) -> tuple[date, str]:
    try:
        data, ident = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return date.fromisoformat(data), ident
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise ErroNegocio("cursor_invalido", "Cursor inválido.") from exc


async def _todos(
    session: AsyncSession, utilizador_id: uuid.UUID, tipo: TipoMovimento
) -> list[Movimento]:
    participacoes = await candidaturas.minhas_participacoes(session, utilizador_id)
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    bancos = await onboarding.nomes_dos_bancos(session, {p.banco_id for p in participacoes})
    banco_da = {p.id: bancos.get(p.banco_id) for p in participacoes}
    itens: list[Movimento] = []
    if tipo in ("todos", "contribuicoes"):
        for c in await liquidacao.contribuicoes_creditadas(session, utilizador_id):
            k = kixikilas.get(c.kixikila_id)
            itens.append(
                Movimento(
                    id=f"contribuicao:{c.id}",
                    tipo="contribuicao",
                    data=c.data_instrucao,
                    valor=-c.valor,
                    descricao=f"Contribuição {k.referencia if k else ''}".strip(),
                    referencia=k.referencia if k else None,
                    kixikila_id=c.kixikila_id,
                    banco=banco_da.get(c.participacao_id),
                    ciclo=c.ciclo_numero,
                    ciclos=k.participantes if k else None,
                    cabeca=None,
                    comissao=None,
                )
            )
    if tipo in ("todos", "recebimentos"):
        for r in await liquidacao.pagamentos_confirmados(session, [p.id for p in participacoes]):
            k = kixikilas.get(r.kixikila_id)
            cabeca = k.contribuicao_mensal * k.participantes if k else None
            itens.append(
                Movimento(
                    id=f"recebimento:{r.instrucao_id}",
                    tipo="recebimento",
                    data=r.data_liquidacao,
                    valor=r.valor,
                    descricao=f"Recebimento {k.referencia if k else ''}".strip(),
                    referencia=k.referencia if k else None,
                    kixikila_id=r.kixikila_id,
                    banco=banco_da.get(r.participacao_id),
                    ciclo=r.ciclo_numero,
                    ciclos=k.participantes if k else None,
                    cabeca=cabeca,
                    comissao=cabeca - r.valor if cabeca is not None else None,
                )
            )
    if tipo in ("todos", "taxas"):
        for t in await faturacao.movimentos_de_taxa(session, utilizador_id):
            itens.append(
                Movimento(
                    id=f"taxa:{t.taxa_id}",
                    tipo="taxa",
                    data=t.em.date(),
                    valor=-t.valor,
                    descricao=t.descricao,
                    referencia=None,
                    kixikila_id=None,
                    banco=None,
                    ciclo=None,
                    ciclos=None,
                    cabeca=None,
                    comissao=None,
                )
            )
    return sorted(itens, key=lambda m: (m.data, m.id), reverse=True)


async def movimentos(
    session: AsyncSession,
    utilizador_id: uuid.UUID,
    tipo: TipoMovimento = "todos",
    cursor: str | None = None,
) -> PaginaMovimentos:
    """RF-CAR-02 (ecrãs 11 e 20): contribuições creditadas, recebimentos confirmados (com a
    comissão descontada) e taxas anuais pagas, dos mais recentes para os mais antigos, com
    cursor; na primeira página, também os próximos movimentos."""
    itens = await _todos(session, utilizador_id, tipo)
    if cursor:
        depois = _ler_cursor(cursor)
        itens = [m for m in itens if (m.data, m.id) < depois]
    pagina = itens[:_POR_PAGINA]
    return PaginaMovimentos(
        itens=pagina,
        proximo_cursor=_cursor(pagina[-1]) if len(itens) > _POR_PAGINA else None,
        proximos=await _proximos(session, utilizador_id) if cursor is None else [],
    )
