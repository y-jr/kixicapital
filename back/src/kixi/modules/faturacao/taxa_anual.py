"""RF-FAT-01: o job que gera as taxas anuais vencidas (`kixi.faturacao.taxa_anual`, 05:30).

Ficheiro interno do módulo: os outros usam-no por `faturacao/service.py`. Usa as
candidaturas e o mercado, que dependem do `service.py` deste módulo (regra 6.6 na
candidatura), por isso o `service.py` importa-o tarde.

Para cada utilizador com uma participação ativa:

1. a primeira ativação é o menor `kixikila.ativada_em` entre as suas participações ativas
   ou concluídas (no fuso de Angola);
2. o ano devido é o do último aniversário até hoje (o 1.º aniversário é o primeiro, a
   confirmar; 29/02 → 28/02);
3. só é cobrado quem tem, nesse aniversário, uma participação ativa numa kixikila já
   ativada, com um mandato cujo texto autoriza o valor da taxa em vigor (a confirmar: quem
   não tem não paga esse ano);
4. a taxa nasce `pendente`, com o valor e o IVA do parâmetro em vigor hoje, e o
   participante recebe o aviso `taxa_anual_a_debitar`.

Revisão S5 (ponto 3): quem só tem mandatos que não autorizam a taxa (ex.: v1.1) não fica
com uma taxa `pendente`, porque ela nunca seria debitada: ficaria eterna no comprovativo,
seria debitada mais tarde por um mandato posterior que não existia no aniversário, e o
aviso prometeria um débito que não acontece. Esse ano não é cobrado e conta em
`sem_mandato_que_autorize` (e num log, só com o número). A confirmar com a equipa Kixi.

Idempotente: uma taxa por utilizador e ano (UNIQUE, `ON CONFLICT DO NOTHING`); o job pode
correr duas vezes (`acks_late`). O débito entra no lote de cobrança seguinte (CLKC).
"""

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.ids import uuid7
from kixi.modules.auditoria.service import com_acao
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.faturacao.domain import aniversario, ano_devido, valores
from kixi.modules.faturacao.models import TaxaAnual
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.parametros.service import parametros_financeiros, parametros_taxa_anual

_POR_INSERCAO = 1000
_log = logging.getLogger("kixi.faturacao")


@dataclass(frozen=True, slots=True)
class ResultadoTaxas:
    geradas: int = 0
    consideradas: int = 0  # utilizadores com uma participação ativa
    sem_mandato_que_autorize: int = 0  # ativos no aniversário, mas sem mandato que autorize


async def gerar_taxas_vencidas(session: AsyncSession, hoje: date | None = None) -> ResultadoTaxas:
    """Gera as taxas `pendente` vencidas até `hoje`. Faz commit."""
    hoje = hoje or mercado.hoje()
    zona = ZoneInfo(get_settings().fuso_horario)
    politica = parametros_taxa_anual()
    financeiros = parametros_financeiros()
    participacoes = await candidaturas.participacoes_para_taxa_anual(session)
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    ativada_em: dict[uuid.UUID, date] = {
        k.id: k.ativada_em.astimezone(zona).date()
        for k in kixikilas.values()
        if k.ativada_em is not None
    }
    por_utilizador: dict[uuid.UUID, list[candidaturas.Participacao]] = defaultdict(list)
    for p in participacoes:
        if p.kixikila_id in ativada_em:
            por_utilizador[p.utilizador_id].append(p)

    taxa = valores(financeiros.taxa_anual, financeiros.iva_taxa)
    devidas: list[tuple[uuid.UUID, int, date]] = []
    sem_mandato = 0
    for utilizador_id in sorted(por_utilizador):
        ps = por_utilizador[utilizador_id]
        primeira = min(ativada_em[p.kixikila_id] for p in ps)
        ano = ano_devido(primeira, hoje, politica.cobrar_no_ano_da_ativacao)
        if ano is None:
            continue
        vence_em = aniversario(primeira, ano)
        # A confirmar: só quem tem, no aniversário, uma participação ativa com mandato.
        ativas = [
            p
            for p in ps
            if p.estado == "ativa"
            and p.mandato_aceite_em is not None
            and ativada_em[p.kixikila_id] <= vence_em
        ]
        if not ativas:
            continue
        # M2 e ponto 3 (revisão S5): e com um mandato que autoriza este valor.
        if any(politica.autoriza(p.mandato_versao, taxa.valor) for p in ativas):
            devidas.append((utilizador_id, ano, vence_em))
        else:
            sem_mandato += 1
    if sem_mandato:
        _log.warning("taxa_anual_sem_mandato_que_autorize", extra={"utilizadores": sem_mandato})

    novas: list[tuple[uuid.UUID, uuid.UUID, int]] = []
    async with com_acao(session, "gerar_taxa_anual"):
        for inicio in range(0, len(devidas), _POR_INSERCAO):
            lote = devidas[inicio : inicio + _POR_INSERCAO]
            inseridas = await session.execute(
                pg_insert(TaxaAnual)
                .values(
                    [
                        {
                            "id": uuid7(),
                            "utilizador_id": utilizador_id,
                            "ano": ano,
                            "valor": taxa.valor,
                            "iva": taxa.iva,
                            "vence_em": vence_em,
                            "parametros_versao": financeiros.versao,
                            "estado": "pendente",
                            "tentativas": 0,
                            "falhas": 0,
                        }
                        for utilizador_id, ano, vence_em in lote
                    ]
                )
                .on_conflict_do_nothing(index_elements=["utilizador_id", "ano"])
                .returning(TaxaAnual.id, TaxaAnual.utilizador_id, TaxaAnual.ano)
            )
            novas.extend(inseridas.all())
    # RF-NOT-01 (aviso de débito, obrigatório): só as taxas novas; idempotente pela taxa.
    # B5 (revisão S5): um aviso recusado pela minimização não desfaz as taxas.
    for taxa_id, utilizador_id, ano in novas:
        try:
            await notificacoes.notificar(
                session,
                "taxa_anual_a_debitar",
                referencia=f"taxa:{taxa_id}",
                utilizador_id=utilizador_id,
                dados={"valor": taxa.valor, "ano": ano, "taxa_id": taxa_id},
            )
        except notificacoes.DadosInvalidos:
            _log.error("notificacao_recusada", extra={"evento": "taxa_anual_a_debitar"})
    await session.commit()
    return ResultadoTaxas(
        geradas=len(novas),
        consideradas=len(por_utilizador),
        sem_mandato_que_autorize=sem_mandato,
    )
