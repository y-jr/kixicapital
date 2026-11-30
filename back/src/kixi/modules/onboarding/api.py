"""Validação bancária do participante (RF-ONB-01 a 05) e fila do banco (RF-BKO-01)."""

import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import hash_pesquisa
from kixi.core.contexto import contexto_atual
from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.auditoria.service import registar_evento
from kixi.modules.identidade import service as identidade
from kixi.modules.notificacoes.service import Mensageiro, Mensagem, get_mensageiro
from kixi.modules.onboarding import service
from kixi.modules.onboarding.models import ValidacaoBancaria
from kixi.modules.parametros.service import (
    NivelMercado,
    parametros_financeiros,
    parametros_validacao,
)

router = APIRouter(tags=["onboarding"])
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)
Operador = Annotated[dict[str, Any], Depends(_banco)]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _banco_do(user: dict[str, Any]) -> uuid.UUID:
    """O banco vem sempre do token, nunca do pedido (TC-17)."""
    banco = user.get("banco")
    if not banco:
        raise ErroNegocio("sem_banco", "Operador sem banco associado.", status=403)
    return uuid.UUID(banco)


class BancoPublico(BaseModel):
    id: UUID
    codigo: str
    nome: str


@router.get("/bancos")
async def listar_bancos(
    session: Sessao,
    redis: Annotated[Redis, Depends(get_redis)],
    resposta: Response,
) -> list[BancoPublico]:
    """Bancos ativos para o registo (ecrã 05). Público e só com dados públicos. Caminho
    novo (não está na secção 11). Limitado por IP (RNF-09) e guardável em cache 5 min."""
    contexto = contexto_atual()
    ip = hash_pesquisa(contexto.ip if contexto and contexto.ip else "?", "ip")[:32]
    await limitar(redis, f"bancos:{ip}", 60, 60)
    resposta.headers["Cache-Control"] = "public, max-age=300"
    return [
        BancoPublico(id=b.id, codigo=b.codigo, nome=b.nome)
        for b in await service.listar_bancos_ativos(session)
    ]


# --- B03: fila de validações -----------------------------------------------------------------


class ValidacaoNaFila(BaseModel):
    id: UUID
    cliente: str
    bi_mascarado: str
    conta_mascarada: str
    salario_validado: int | None  # cêntimos
    pedido_em: datetime
    prazo_decisao: date
    estado: str  # pendente | aprovada | rejeitada | expirada


EstadoFiltro = Literal["pendente", "aprovada", "rejeitada", "expirada"]


@router.get("/banco/validacoes")
async def fila_validacoes(
    user: Operador,
    session: Sessao,
    estado: EstadoFiltro | None = None,
    pagina: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> list[ValidacaoNaFila]:
    """RF-BKO-01, mockup B03. Só clientes do banco do operador (TC-17); BI e conta
    mascarados; pendentes primeiro, 100 por página."""
    validacoes = await service.listar_validacoes(session, _banco_do(user), estado, pagina)
    resumos = await identidade.resumos_participantes(
        session, [(v.utilizador_id, v.conta_bancaria_id) for v in validacoes]
    )
    agora = datetime.now(UTC)
    return [
        ValidacaoNaFila(
            id=v.id,
            cliente=resumos[v.utilizador_id].nome_completo,
            bi_mascarado=resumos[v.utilizador_id].bi_mascarado,
            conta_mascarada=resumos[v.utilizador_id].conta_mascarada,
            salario_validado=v.salario_validado,
            pedido_em=v.criado_em,
            prazo_decisao=v.prazo_decisao,
            estado=service.estado_efetivo(v, agora),
        )
        for v in validacoes
        if v.utilizador_id in resumos
    ]


# --- B04: detalhe e decisão ------------------------------------------------------------------


class DadosCliente(BaseModel):
    """Em claro só enquanto o pedido está pendente; depois, mascarados."""

    nome_completo: str
    data_nascimento: date | None
    bilhete_identidade: str
    nif: str | None
    numero_conta: str
    completos: bool


class ValidacaoDetalhe(BaseModel):
    id: UUID
    estado: str
    pedido_em: datetime
    prazo_decisao: date
    cliente: DadosCliente
    salario_validado: int | None
    titularidade_confirmada: bool | None
    credito_regular: bool | None
    motivo: str | None
    decidido_em: datetime | None
    expira_em: datetime | None
    # Para o B04 mostrar a capacidade resultante sem escrever as percentagens na app
    # (regra 8): capacidade = limite × salário (regra 6.3).
    limites_por_nivel: dict[NivelMercado, str]
    validade_meses: int  # "Revalidar em" (RF-ONB-04)


def _detalhe(v: ValidacaoBancaria, cliente: DadosCliente) -> ValidacaoDetalhe:
    agora = datetime.now(UTC)
    return ValidacaoDetalhe(
        id=v.id,
        estado=service.estado_efetivo(v, agora),
        pedido_em=v.criado_em,
        prazo_decisao=v.prazo_decisao,
        cliente=cliente,
        salario_validado=v.salario_validado,
        titularidade_confirmada=v.titularidade_confirmada,
        credito_regular=v.credito_regular,
        motivo=v.motivo,
        decidido_em=v.validado_em,
        expira_em=v.expira_em,
        limites_por_nivel={
            nivel: str(limite)
            for nivel, limite in parametros_financeiros().limite_por_nivel.items()
        },
        validade_meses=parametros_validacao().validade_meses,
    )


@router.get("/banco/validacoes/{validacao_id}")
async def detalhe_validacao(
    validacao_id: UUID,
    user: Operador,
    session: Sessao,
    redis: Annotated[Redis, Depends(get_redis)],
) -> ValidacaoDetalhe:
    """Mockup B04. Os dados completos só aparecem enquanto o pedido está pendente, limitados
    por operador e por hora, e cada consulta fica na auditoria (RF-BKO-06, Lei 22/11).
    Depois da decisão, o detalhe mostra os dados mascarados. Caminho novo."""
    banco = _banco_do(user)
    validacao = await service.obter_validacao(session, banco, validacao_id)
    if validacao.estado != "pendente":
        [resumo] = (
            await identidade.resumos_participantes(
                session, [(validacao.utilizador_id, validacao.conta_bancaria_id)]
            )
        ).values()
        return _detalhe(
            validacao,
            DadosCliente(
                nome_completo=resumo.nome_completo,
                data_nascimento=None,
                bilhete_identidade=resumo.bi_mascarado,
                nif=None,
                numero_conta=resumo.conta_mascarada,
                completos=False,
            ),
        )
    await limitar(
        redis,
        f"dados_completos:{user['sub']}",
        parametros_validacao().consultas_dados_completos_por_hora,
        3600,
    )
    dados = await identidade.dados_completos(
        session, validacao.utilizador_id, validacao.conta_bancaria_id, banco
    )
    await registar_evento(
        session,
        "consultar_dados_completos",
        "utilizador",
        str(validacao.utilizador_id),
        {"validacao_id": str(validacao.id)},
    )
    await session.commit()
    return _detalhe(validacao, DadosCliente(**asdict(dados), completos=True))


class DecisaoValidacao(BaseModel):
    aprovado: bool
    salario_mensal_liquido: int | None = Field(default=None, gt=0)  # cêntimos; se aprovado
    titularidade_confirmada: bool = False
    credito_regular: bool = False
    motivo: str | None = Field(default=None, max_length=500)  # obrigatório se rejeitado


async def _avisar(
    session: AsyncSession,
    mensageiro: Mensageiro,
    tarefas: BackgroundTasks,
    validacao: ValidacaoBancaria,
) -> None:
    """Mockup 06: "Avisamos-te por SMS". TODO(RF-NOT, S5): passar para o módulo de
    notificações (modelos, preferências, novas tentativas). Sem dados pessoais no texto."""
    telefone = await identidade.telefone_de(session, validacao.utilizador_id)
    if telefone is None:
        return
    banco = await service.nome_do_banco(session, validacao.banco_id)
    if validacao.estado == "aprovada":
        texto = (
            f"Kixi Capital: o {banco} validou a tua conta. Já te podes candidatar às "
            "kixikilas no mercado."
        )
    else:
        texto = f"Kixi Capital: o {banco} não validou a tua conta. Vê o motivo na app."
    tarefas.add_task(mensageiro.enviar, Mensagem("sms", telefone, "Validação Kixi", texto))


@router.post("/banco/validacoes/{validacao_id}/decisao", status_code=status.HTTP_204_NO_CONTENT)
async def decidir_validacao(
    validacao_id: UUID,
    decisao: DecisaoValidacao,
    user: Operador,
    session: Sessao,
    tarefas: BackgroundTasks,
    mensageiro: Annotated[Mensageiro, Depends(get_mensageiro)],
) -> Response:
    """RF-ONB-02/03: o salário validado é a única fonte de capacidade."""
    validacao = await service.decidir(
        session,
        banco_id=_banco_do(user),
        validacao_id=validacao_id,
        operador_id=uuid.UUID(user["sub"]),
        aprovado=decisao.aprovado,
        salario_mensal_liquido=decisao.salario_mensal_liquido,
        titularidade_confirmada=decisao.titularidade_confirmada,
        credito_regular=decisao.credito_regular,
        motivo=decisao.motivo,
    )
    await _avisar(session, mensageiro, tarefas, validacao)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class NovaValidacao(BaseModel):
    id: UUID
    prazo_decisao: date


@router.post("/banco/validacoes/{validacao_id}/revalidar", status_code=status.HTTP_201_CREATED)
async def revalidar(validacao_id: UUID, user: Operador, session: Sessao) -> NovaValidacao:
    """RF-ONB-04: o banco pede uma nova validação. Caminho novo (não está na secção 11)."""
    nova = await service.pedir_revalidacao(
        session, banco_id=_banco_do(user), validacao_id=validacao_id
    )
    return NovaValidacao(id=nova.id, prazo_decisao=nova.prazo_decisao)
