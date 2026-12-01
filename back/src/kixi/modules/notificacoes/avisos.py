"""Aviso prévio do débito (RF-NOT-01: "3 dias antes da contribuição"), job diário
`kixi.notificacoes.aviso_debito`.

Avisa cada participante das kixikilas ativas cujo débito (D−5, ecrã 13) cai nos próximos 3
dias de calendário (a confirmar). A janela, e não só o dia exato, faz com que um dia em que
o job não correu não fique sem aviso; a chave única (aviso_debito, ciclo, participante,
canal) faz com que reexecutar não duplique. O texto diz a data, não "em 3 dias".

Importado só quando corre (usa candidaturas, mercado e liquidação, que usam este módulo).
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.parametros.service import parametros_notificacoes


async def avisar_debitos(session: AsyncSession, hoje: date | None = None) -> int:
    from kixi.modules.notificacoes.service import notificar

    hoje = hoje or datetime.now(ZoneInfo(get_settings().fuso_horario)).date()
    fim = hoje + timedelta(days=parametros_notificacoes().aviso_debito_dias)
    ciclos = await liquidacao.ciclos_por_cobrar_entre(session, hoje + timedelta(days=1), fim)
    kixikilas = await mercado.por_ids(session, {c.kixikila_id for c in ciclos})
    total = 0
    for ciclo in ciclos:
        kixikila = kixikilas.get(ciclo.kixikila_id)
        if kixikila is None or kixikila.estado != "ativa":
            continue
        for p in await candidaturas.ativas_da_kixikila(session, kixikila.id):
            total += await notificar(
                session,
                "aviso_debito",
                utilizador_id=p.utilizador_id,
                referencia=str(ciclo.id),
                dados={
                    "referencia": kixikila.referencia,
                    "kixikila_id": kixikila.id,
                    "participacao_id": p.id,
                    "ciclo_id": ciclo.id,
                    "conta_id": p.conta_bancaria_id,
                    "valor": kixikila.contribuicao_mensal,
                    "data": ciclo.data_instrucao,
                    "numero": ciclo.numero,
                    "total": kixikila.participantes,
                },
            )
        await session.commit()
    return total
