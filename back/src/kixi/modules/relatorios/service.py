"""Interface pública do módulo relatorios.

Indicadores e exportações (RF-BKO-05).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Só leitura: os dados vêm dos `service.py` dos outros módulos (nunca das tabelas deles).
Nenhum relatório tem dados pessoais (RNF-13): só contagens, valores agregados, bancos e
referências de kixikilas. Cada consulta ou exportação fica auditada (`consultar_relatorio`,
`exportar_relatorio`) com os filtros e o n.º de linhas.

As colunas de cada relatório são uma proposta: `# a confirmar` com a equipa Kixi.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.excecoes import ErroNegocio
from kixi.modules.auditoria.service import registar_evento
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import parametros_relatorios
from kixi.modules.razao import service as razao
from kixi.modules.relatorios.domain import (
    Coluna,
    ExcecaoParaRelatorio,
    Periodo,
    PeriodoInvalido,
    Tabela,
    TipoRelatorio,
    contar_excecoes,
    faixa_idade,
    para_csv,
    periodo,
    somar_anos,
)

__all__ = ["Formato", "Relatorio", "TipoRelatorio", "gerar", "para_csv"]

Formato = Literal["json", "csv"]


@dataclass(frozen=True, slots=True)
class Relatorio:
    tipo: TipoRelatorio
    gerado_em: datetime
    periodo: Periodo | None  # None nos relatórios que são um retrato de agora
    banco_id: uuid.UUID | None
    tabela: Tabela


def _limites_do_mes(mes: date) -> tuple[datetime, datetime]:
    """[início, fim[ do mês no fuso de Angola (as datas do razão são as de registo)."""
    seguinte = (mes + timedelta(days=32)).replace(day=1)
    return razao.fim_do_dia(mes - timedelta(days=1)), razao.fim_do_dia(seguinte - timedelta(days=1))


async def _bancos(session: AsyncSession, banco_id: uuid.UUID | None) -> list[onboarding.Banco]:
    bancos = await onboarding.listar_bancos(session)
    return [b for b in bancos if banco_id is None or b.id == banco_id]


# --- volume -----------------------------------------------------------------------------------

_COLUNAS_VOLUME = [  # a confirmar
    Coluna("mes", "Mês", "texto"),
    Coluna("banco_codigo", "Código do banco", "texto"),
    Coluna("banco", "Banco", "texto"),
    Coluna("contribuicoes", "Contribuições pedidas", "inteiro"),
    Coluna("contribuicoes_creditadas", "Contribuições creditadas", "inteiro"),
    Coluna("contribuicoes_em_falta", "Contribuições em falta", "inteiro"),
    Coluna("valor_contribuicoes", "Valor das contribuições (cêntimos)", "centimos"),
    Coluna("cabecas_pagas", "Cabeças pagas", "inteiro"),
    Coluna("valor_pago", "Valor pago (cêntimos)", "centimos"),
]


async def _volume(
    session: AsyncSession, p: Periodo, banco_id: uuid.UUID | None, hoje: date
) -> Tabela:
    """Por mês (D0 no mês) e por banco do participante: as contribuições pedidas, as
    creditadas no FLG e as em falta, e o valor pedido; e as cabeças pagas no mês (retorno
    do banco confirmado), pelo banco do beneficiário. Por mês, uma linha "Todos" com o
    total (as cabeças pagas do "Todos" vêm do razão, pela data de registo)."""
    tabela = Tabela(_COLUNAS_VOLUME)
    bancos = await _bancos(session, banco_id)
    for mes in p.meses():
        ultimo = (mes + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        # `resumo_do_banco` conta "em falta" o que tem o D0 antes do dia que recebe.
        referencia = min(ultimo, hoje) if mes <= hoje else mes
        desde, ate = _limites_do_mes(mes)
        pagos = await liquidacao.pagamentos_confirmados_entre(session, desde, ate)
        beneficiarios = await candidaturas.participacoes_por_ids(session, {b for b, _ in pagos})
        pagas_por_banco: dict[uuid.UUID, list[int]] = {}
        for beneficiario, valor in pagos:
            banco_do_beneficiario = beneficiarios[beneficiario].banco_id
            contagem = pagas_por_banco.setdefault(banco_do_beneficiario, [0, 0])
            contagem[0] += 1
            contagem[1] += valor
        total = [0, 0, 0, 0]
        for banco in bancos:
            r = await liquidacao.resumo_do_banco(session, banco.id, set(), referencia)
            valores = [r.contribuicoes_mes, r.creditadas_mes, r.em_falta_mes, r.valor_mes]
            total = [a + b for a, b in zip(total, valores, strict=True)]
            tabela.linhas.append(
                {
                    "mes": f"{mes:%Y-%m}",
                    "banco_codigo": banco.codigo,
                    "banco": banco.nome,
                    "contribuicoes": r.contribuicoes_mes,
                    "contribuicoes_creditadas": r.creditadas_mes,
                    "contribuicoes_em_falta": r.em_falta_mes,
                    "valor_contribuicoes": r.valor_mes,
                    "cabecas_pagas": pagas_por_banco.get(banco.id, [0, 0])[0],
                    "valor_pago": pagas_por_banco.get(banco.id, [0, 0])[1],
                }
            )
        if banco_id is None:
            pagas, valor_pago = await razao.resumo_por_tipo(
                session, "pagamento_confirmado", desde, ate
            )
            tabela.linhas.append(
                {
                    "mes": f"{mes:%Y-%m}",
                    "banco_codigo": None,
                    "banco": "Todos",
                    "contribuicoes": total[0],
                    "contribuicoes_creditadas": total[1],
                    "contribuicoes_em_falta": total[2],
                    "valor_contribuicoes": total[3],
                    "cabecas_pagas": pagas,
                    "valor_pago": valor_pago,
                }
            )
    return tabela


# --- comissão por banco -----------------------------------------------------------------------

_COLUNAS_COMISSAO = [  # a confirmar (IVA sobre os 0,3% por decidir com o fiscalista)
    Coluna("mes", "Mês", "texto"),
    Coluna("banco_codigo", "Código do banco", "texto"),
    Coluna("banco", "Banco", "texto"),
    Coluna("comissao", "Comissão apurada (cêntimos)", "centimos"),
]


async def _comissao_banco(session: AsyncSession, p: Periodo, banco_id: uuid.UUID | None) -> Tabela:
    """A parte dos bancos (0,3% da cabeça, regra 6.1) apurada nas liquidações (D0) de cada
    mês: o crédito em "Comissão a pagar ao banco" (razão)."""
    tabela = Tabela(_COLUNAS_COMISSAO)
    bancos = await _bancos(session, banco_id)
    for mes in p.meses():
        desde, ate = _limites_do_mes(mes)
        for banco in bancos:
            conta = razao.CodigoConta(razao.TipoConta.COMISSAO_A_PAGAR_BANCO, str(banco.id))
            valor = await razao.soma_creditos(session, conta, desde, ate, "liquidacao_ciclo")
            tabela.linhas.append(
                {
                    "mes": f"{mes:%Y-%m}",
                    "banco_codigo": banco.codigo,
                    "banco": banco.nome,
                    "comissao": valor,
                }
            )
    return tabela


# --- kixikilas ativas -------------------------------------------------------------------------

_COLUNAS_KIXIKILAS = [  # a confirmar
    Coluna("referencia", "Referência", "texto"),
    Coluna("estado", "Estado", "texto"),
    Coluna("nivel", "Nível", "texto"),
    Coluna("banco_codigo", "Código do banco criador", "texto"),
    Coluna("banco", "Banco criador", "texto"),
    Coluna("participantes", "Participantes", "inteiro"),
    Coluna("contribuicao_mensal", "Contribuição mensal (cêntimos)", "centimos"),
    Coluna("cabeca", "Cabeça (cêntimos)", "centimos"),
    Coluna("data_inicio", "Início", "data"),
    Coluna("data_fim", "Último mês", "data"),
]


async def _kixikilas_ativas(
    session: AsyncSession, p: Periodo | None, banco_id: uuid.UUID | None
) -> Tabela:
    """As kixikilas em curso (ativas ou suspensas) com meses no período."""
    tabela = Tabela(_COLUNAS_KIXIKILAS)
    kixikilas = await mercado.listar_em_curso(
        session, banco_id, p.de if p else None, p.ate if p else None
    )
    bancos = await onboarding.bancos_por_ids(session, {k.banco_criador_id for k in kixikilas})
    for k in kixikilas:
        banco = bancos.get(k.banco_criador_id)
        tabela.linhas.append(
            {
                "referencia": k.referencia,
                "estado": k.estado,
                "nivel": k.nivel,
                "banco_codigo": banco.codigo if banco else None,
                "banco": banco.nome if banco else None,
                "participantes": k.participantes,
                "contribuicao_mensal": k.contribuicao_mensal,
                "cabeca": k.contribuicao_mensal * k.participantes,
                "data_inicio": k.data_inicio.isoformat(),
                "data_fim": mercado.data_fim(k).isoformat(),
            }
        )
    return tabela


# --- participantes ----------------------------------------------------------------------------

_COLUNAS_PARTICIPANTES = [  # a confirmar
    Coluna("dimensao", "Dimensão", "texto"),
    Coluna("valor", "Valor", "texto"),
    Coluna("banco_codigo", "Código do banco", "texto"),
    Coluna("banco", "Banco", "texto"),
    Coluna("participantes", "Participantes", "inteiro"),
]


async def _participantes(session: AsyncSession, banco_id: uuid.UUID | None) -> Tabela:
    """Retrato de agora, só com contagens (RNF-13): por estado da conta e banco da conta
    principal; e por nível das kixikilas em que tem participação viva e banco."""
    tabela = Tabela(_COLUNAS_PARTICIPANTES)
    bancos = {b.id: b for b in await onboarding.listar_bancos(session)}
    for estado, banco, n in await identidade.contagens_participantes(session, banco_id):
        b = bancos.get(banco)
        tabela.linhas.append(
            {
                "dimensao": "estado",
                "valor": estado,
                "banco_codigo": b.codigo if b else None,
                "banco": b.nome if b else None,
                "participantes": n,
            }
        )
    for (nivel, banco), n in (
        await candidaturas.participantes_por_nivel(session, banco_id)
    ).items():
        b = bancos.get(banco)
        tabela.linhas.append(
            {
                "dimensao": "nivel",
                "valor": nivel,
                "banco_codigo": b.codigo if b else None,
                "banco": b.nome if b else None,
                "participantes": n,
            }
        )
    return tabela


# --- exceções ---------------------------------------------------------------------------------

_COLUNAS_EXCECOES = [  # a confirmar
    Coluna("tipo", "Tipo", "texto"),
    Coluna("estado", "Estado", "texto"),
    Coluna("banco_codigo", "Código do banco", "texto"),
    Coluna("banco", "Banco", "texto"),
    Coluna("idade", "Tempo em aberto", "texto"),
    Coluna("excecoes", "Exceções", "inteiro"),
]


async def _excecoes(
    session: AsyncSession, p: Periodo, banco_id: uuid.UUID | None, hoje: date
) -> Tabela:
    """As exceções em aberto no período (O07, regra 6.5), contadas por tipo, estado, banco
    responsável e tempo em aberto (até hoje, ou até à resolução). Só contagens (RNF-13)."""
    limites = parametros_relatorios().faixas_idade_excecoes_dias
    faixas = [faixa_idade(dias, limites) for dias in (0, *(limite + 1 for limite in limites))]
    excecoes = [
        ExcecaoParaRelatorio(tipo, estado, str(banco) if banco else None, aberta, resolvida)
        for tipo, estado, banco, aberta, resolvida in await liquidacao.excecoes_para_relatorio(
            session, p.de, p.ate, banco_id
        )
    ]
    bancos = {str(b.id): b for b in await onboarding.listar_bancos(session)}
    tabela = Tabela(_COLUNAS_EXCECOES)
    contagem = contar_excecoes(excecoes, hoje, limites)
    for (tipo, estado, banco, idade), n in sorted(
        contagem.items(),
        key=lambda item: (item[0][0], item[0][1], item[0][2] or "", faixas.index(item[0][3])),
    ):
        b = bancos.get(banco) if banco else None
        tabela.linhas.append(
            {
                "tipo": tipo,
                "estado": estado,
                "banco_codigo": b.codigo if b else None,
                "banco": b.nome if b else None,
                "idade": idade,
                "excecoes": n,
            }
        )
    return tabela


# --- caso de uso ------------------------------------------------------------------------------


async def gerar(
    session: AsyncSession,
    tipo: TipoRelatorio,
    *,
    de: date | None,
    ate: date | None,
    banco_id: uuid.UUID | None,
    formato: Formato,
    hoje: date | None = None,
) -> Relatorio:
    """Gera o relatório e audita a consulta ou a exportação (faz commit do evento)."""
    pr = parametros_relatorios()
    hoje = hoje or mercado.hoje()  # Africa/Luanda
    try:
        p = periodo(
            de,
            ate,
            hoje,
            pr.meses_por_omissao,
            pr.meses_max,
            minimo=pr.data_minima,
            maximo=somar_anos(hoje, pr.anos_futuro_max),
        )
    except PeriodoInvalido as exc:
        raise ErroNegocio("periodo_invalido", str(exc).capitalize() + ".", status=422) from exc

    retrato = tipo is TipoRelatorio.PARTICIPANTES
    if tipo is TipoRelatorio.VOLUME:
        tabela = await _volume(session, p, banco_id, hoje)
    elif tipo is TipoRelatorio.COMISSAO_BANCO:
        tabela = await _comissao_banco(session, p, banco_id)
    elif tipo is TipoRelatorio.KIXIKILAS_ATIVAS:
        # Sem `de` nem `ate`, todas as que estão em curso (não só as dos últimos meses).
        tabela = await _kixikilas_ativas(session, p if de or ate else None, banco_id)
        retrato = not (de or ate)
    elif tipo is TipoRelatorio.PARTICIPANTES:
        tabela = await _participantes(session, banco_id)
    else:
        tabela = await _excecoes(session, p, banco_id, hoje)

    await registar_evento(
        session,
        "exportar_relatorio" if formato == "csv" else "consultar_relatorio",
        "relatorio",
        tipo.value,
        {
            "formato": formato,
            "de": None if retrato else p.de.isoformat(),
            "ate": None if retrato else p.ate.isoformat(),
            "banco_id": str(banco_id) if banco_id else None,
            "linhas": len(tabela.linhas),
        },
    )
    await session.commit()
    return Relatorio(tipo, datetime.now(UTC), None if retrato else p, banco_id, tabela)
