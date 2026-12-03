"""Candidaturas, mandato e ordem de recebimento (RF-CAN, RF-ORD)."""

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.money import formatar_kz
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, chave_idempotencia, exige_papel
from kixi.modules.candidaturas import service
from kixi.modules.elegibilidade.service import capacidade_no_nivel
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes.service import Mensageiro, get_mensageiro
from kixi.modules.onboarding.service import (
    nomes_dos_bancos,
    salarios_vigentes,
    validacoes_pendentes,
)
from kixi.modules.parametros.service import (
    NivelMercado,
    parametros_financeiros,
    parametros_ordem,
)

router = APIRouter(tags=["candidaturas"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
_participante = exige_papel(Papel.PARTICIPANTE)
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)


class NovaCandidatura(BaseModel):
    preferencias: list[int] = Field(min_length=1, max_length=12)  # posições por ordem


class DecisaoCandidatura(BaseModel):
    aprovado: bool
    motivo_codigo: str | None = Field(default=None, max_length=40)  # B06
    mensagem: str | None = Field(default=None, max_length=1000)  # visível na app; até 500


class Candidatura(BaseModel):
    """Ecrãs 10 e 12: a candidatura e, depois do sorteio, a posição e a data em que recebe."""

    id: UUID
    kixikila_id: UUID
    estado: str
    preferencias: list[int]
    analise_ate: datetime  # o banco responde até aqui (RF-CAN-05)
    banco: str  # o banco do participante, que analisa (ecrã 10)
    referencia: str
    banco_criador: str
    contribuicao_mensal: int  # cêntimos
    participantes: int
    kixikila_estado: str
    posicao: int | None
    recebe_em: date | None  # D0 do ciclo da posição (RF-ORD-02)
    recebes: int  # cabeça − comissão (regra 6.1)
    motivo: str | None  # mensagem do banco, se rejeitada (B06)
    mandato_aceite_em: datetime | None


async def _candidaturas(
    session: AsyncSession, participacoes: list[service.Participacao]
) -> list[Candidatura]:
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    bancos = await nomes_dos_bancos(
        session,
        {p.banco_id for p in participacoes} | {k.banco_criador_id for k in kixikilas.values()},
    )
    ciclos = await liquidacao.ciclos_dos_beneficiarios(
        session, [p.id for p in participacoes if p.posicao is not None]
    )
    agora = datetime.now(UTC)
    resultado = []
    for p in participacoes:
        k = kixikilas[p.kixikila_id]
        ciclo = ciclos.get(p.id)
        resultado.append(
            Candidatura(
                id=p.id,
                kixikila_id=p.kixikila_id,
                estado=service.estado_efetivo(p, agora),
                preferencias=list(p.preferencias),
                analise_ate=p.analise_ate,
                banco=bancos.get(p.banco_id, ""),
                referencia=k.referencia,
                banco_criador=bancos.get(k.banco_criador_id, ""),
                contribuicao_mensal=k.contribuicao_mensal,
                participantes=k.participantes,
                kixikila_estado=k.estado,
                posicao=p.posicao,
                recebe_em=ciclo.data_liquidacao if ciclo else None,
                recebes=liquidacao.liquido_do_beneficiario(k.contribuicao_mensal, k.participantes),
                motivo=p.motivo if p.estado == "rejeitada" else None,
                mandato_aceite_em=p.mandato_aceite_em,
            )
        )
    return resultado


async def _limitar(redis: Redis, utilizador: str) -> None:
    """Contra ciclos de candidatar e desistir (enchem a fila do banco e a auditoria)."""
    p = parametros_financeiros()
    await limitar(redis, f"candidaturas:{utilizador}", p.candidaturas_por_hora, 3600)


@router.post("/kixikilas/{kixikila_id}/candidaturas", status_code=status.HTTP_201_CREATED)
async def candidatar(
    kixikila_id: UUID,
    pedido: NovaCandidatura,
    user: Annotated[dict[str, Any], Depends(_participante)],
    chave: Annotated[str, Depends(chave_idempotencia)],
    session: Sessao,
    redis: RedisDep,
) -> Candidatura:
    """RF-CAN-01/02/03 (ecrãs 09, 10 e 17): verifica o compromisso global e reserva vaga e
    capacidade numa transação com bloqueios (TC-05, TC-06). Idempotente (RNF-11): uma
    repetição devolve a candidatura original sem gastar a quota do limite."""
    utilizador_id = uuid.UUID(user["sub"])
    repetida = await service.candidatura_repetida(
        session, utilizador_id=utilizador_id, kixikila_id=kixikila_id, chave_idempotencia=chave
    )
    if repetida is not None:
        [candidatura] = await _candidaturas(session, [repetida])
        return candidatura
    await _limitar(redis, user["sub"])
    participacao = await service.candidatar(
        session,
        utilizador_id=utilizador_id,
        kixikila_id=kixikila_id,
        preferencias=pedido.preferencias,
        chave_idempotencia=chave,
    )
    [candidatura] = await _candidaturas(session, [participacao])
    return candidatura


@router.delete("/candidaturas/{candidatura_id}", status_code=status.HTTP_204_NO_CONTENT)
async def desistir(
    candidatura_id: UUID,
    user: Annotated[dict[str, Any], Depends(_participante)],
    session: Sessao,
    redis: RedisDep,
) -> Response:
    """RF-CAN-06: liberta a vaga e a capacidade; recusada depois da ordem (TC-20)."""
    await _limitar(redis, user["sub"])
    await service.desistir(session, uuid.UUID(user["sub"]), candidatura_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/participacoes")
async def minhas_participacoes(
    user: Annotated[dict[str, Any], Depends(_participante)], session: Sessao
) -> list[Candidatura]:
    """As candidaturas e participações do próprio (ecrã 10; a carteira completa é RF-CAR-03)."""
    return await _candidaturas(
        session, await service.minhas_participacoes(session, uuid.UUID(user["sub"]))
    )


# --- RF-CAN-07: mandato (ecrã 14) e calendário (ecrã 13) -------------------------------------


class CicloDoCalendario(BaseModel):
    numero: int
    data_liquidacao: date  # D0, já em dia útil
    meu: bool  # sem nomes dos outros participantes (RNF-13)
    estado: str


class Mandato(BaseModel):
    candidatura_id: UUID
    referencia: str
    banco_criador: str
    banco: str  # o banco do participante, que debita
    conta_mascarada: str | None
    contribuicao_mensal: int
    debitos: int  # n
    total: int  # n × c
    # S4 (regra 6.2): o D-salário do banco criador; cada D0 é este dia + 2 dias úteis.
    dia_salario: int
    primeiro_debito: date
    ultimo_debito: date
    posicao: int
    escolha: int | None  # 1 = 1.ª escolha (ecrã 14: "a tua 2.ª escolha")
    recebe_em: date
    recebes: int
    # O texto que se autoriza vem do servidor; ao aceitar grava-se o seu SHA-256 (prova do
    # que foi mostrado) e a versão, que a app envia de volta.
    texto: str
    versao_texto: str
    assinar_ate: date | None  # prazo dos mandatos (revisão S3; a confirmar)
    aceite_em: datetime | None
    calendario: list[CicloDoCalendario]


class AceitarMandato(BaseModel):
    aceito: Literal[True]  # "Li e autorizo" (ecrã 14)
    versao_texto: str = Field(min_length=1, max_length=20)
    # Step-up (ASVS V4.3): o código SMS pedido em .../mandato/codigo.
    desafio_id: UUID
    codigo: str = Field(min_length=4, max_length=10)


class CodigoConfirmacao(BaseModel):
    desafio_id: UUID
    reenviar_em_segundos: int


def _texto_do_mandato(
    k: mercado.Kixikila,
    banco: str,
    conta: str | None,
    ciclos: list[liquidacao.Ciclo],
    posicao: int,
    recebes: int,
) -> str:
    return parametros_ordem().texto_mandato.format(
        banco=banco,
        conta=conta or "principal",
        valor=formatar_kz(k.contribuicao_mensal),
        debitos=k.participantes,
        periodo=f"no dia de salários ({k.dia_salario}) ou até "
        f"{parametros_financeiros().dias_uteis_apos_salario} dias úteis depois, de "
        f"{ciclos[0].data_liquidacao:%m/%Y} a {ciclos[-1].data_liquidacao:%m/%Y}",
        referencia=k.referencia,
        posicao=posicao,
        recebes=formatar_kz(recebes),
    )


async def _mandato(session: AsyncSession, participacao: service.Participacao) -> Mandato:
    k = await mercado.obter(session, participacao.kixikila_id)
    if participacao.posicao is None or k.estado not in mercado.ESTADOS_COM_ORDEM:
        raise ErroNegocio(
            "mandato_indisponivel", "A ordem de recebimento ainda não foi sorteada.", 409
        )
    ciclos = await liquidacao.ciclos_da_kixikila(session, k.id)
    bancos = await nomes_dos_bancos(session, {participacao.banco_id, k.banco_criador_id})
    meu = next(c for c in ciclos if c.beneficiario_id == participacao.id)
    conta = await identidade.conta_principal_mascarada(session, participacao.utilizador_id)
    recebes = liquidacao.liquido_do_beneficiario(k.contribuicao_mensal, k.participantes)
    banco = bancos.get(participacao.banco_id, "")
    return Mandato(
        candidatura_id=participacao.id,
        referencia=k.referencia,
        banco_criador=bancos.get(k.banco_criador_id, ""),
        banco=banco,
        conta_mascarada=conta,
        contribuicao_mensal=k.contribuicao_mensal,
        debitos=k.participantes,
        total=k.contribuicao_mensal * k.participantes,
        dia_salario=k.dia_salario,
        primeiro_debito=ciclos[0].data_liquidacao,
        ultimo_debito=ciclos[-1].data_liquidacao,
        posicao=participacao.posicao,
        escolha=service.escolha_satisfeita(participacao),
        recebe_em=meu.data_liquidacao,
        recebes=recebes,
        texto=_texto_do_mandato(k, banco, conta, ciclos, participacao.posicao, recebes),
        versao_texto=parametros_ordem().versao_texto_mandato,
        assinar_ate=k.mandatos_ate,
        aceite_em=participacao.mandato_aceite_em,
        calendario=[
            CicloDoCalendario(
                numero=c.numero,
                data_liquidacao=c.data_liquidacao,
                meu=c.beneficiario_id == participacao.id,
                estado=c.estado,
            )
            for c in ciclos
        ],
    )


@router.get("/candidaturas/{candidatura_id}/mandato")
async def ver_mandato(
    candidatura_id: UUID, user: Annotated[dict[str, Any], Depends(_participante)], session: Sessao
) -> Mandato:
    """Ecrãs 13 e 14: o que o participante autoriza e o calendário, sem os nomes dos outros.
    Só o próprio (404 para os outros). Caminho novo."""
    participacao = await service.minha_participacao(session, uuid.UUID(user["sub"]), candidatura_id)
    return await _mandato(session, participacao)


async def _limitar_mandato(redis: Redis, utilizador: str) -> None:
    """Limite próprio (revisão S3): candidaturas e desistências não gastam o do mandato."""
    await limitar(redis, f"mandato:{utilizador}", parametros_ordem().mandatos_por_hora, 3600)


@router.post("/candidaturas/{candidatura_id}/mandato/codigo")
async def pedir_codigo_mandato(
    candidatura_id: UUID,
    user: Annotated[dict[str, Any], Depends(_participante)],
    session: Sessao,
    redis: RedisDep,
    mensageiro: Annotated[Mensageiro, Depends(get_mensageiro)],
) -> CodigoConfirmacao:
    """RF-CAN-07, step-up: código SMS para assinar o mandato (ASVS V4.3). Só se o mandato
    estiver por assinar. Caminho novo."""
    await _limitar_mandato(redis, user["sub"])
    utilizador = uuid.UUID(user["sub"])
    participacao = await service.minha_participacao(session, utilizador, candidatura_id)
    mandato = await _mandato(session, participacao)
    if mandato.aceite_em is not None:
        raise ErroNegocio("ja_assinado", "O mandato já foi assinado.", status=409)
    desafio, reenviar = await identidade.pedir_confirmacao(session, redis, mensageiro, utilizador)
    return CodigoConfirmacao(desafio_id=desafio, reenviar_em_segundos=reenviar)


@router.post("/candidaturas/{candidatura_id}/mandato")
async def aceitar_mandato(
    candidatura_id: UUID,
    pedido: AceitarMandato,
    user: Annotated[dict[str, Any], Depends(_participante)],
    session: Sessao,
    redis: RedisDep,
) -> Mandato:
    """RF-CAN-07: assina o mandato de débito e aceita o calendário, com o código SMS. Grava
    a versão e o SHA-256 do texto mostrado. Com todos os mandatos, a kixikila fica ativa.
    Repetir depois de assinado devolve o mandato (RNF-11)."""
    await _limitar_mandato(redis, user["sub"])
    utilizador = uuid.UUID(user["sub"])
    participacao = await service.minha_participacao(session, utilizador, candidatura_id)
    if participacao.mandato_aceite_em is not None:
        return await _mandato(session, participacao)
    mostrado = await _mandato(session, participacao)  # o texto em vigor, para o SHA-256
    await identidade.confirmar(redis, utilizador, pedido.desafio_id, pedido.codigo)
    participacao = await service.aceitar_mandato(
        session,
        utilizador,
        candidatura_id,
        pedido.versao_texto,
        hashlib.sha256(mostrado.texto.encode()).hexdigest(),
    )
    return await _mandato(session, participacao)


# --- RF-BKO-01, RF-CAN-04: fila e decisão do banco (B05, B06) ---------------------------------


def _banco_do(user: dict[str, Any]) -> uuid.UUID:
    """O banco vem sempre do token, nunca do pedido (TC-17)."""
    banco = user.get("banco")
    if not banco:
        raise ErroNegocio("sem_banco", "Operador sem banco associado.", status=403)
    return uuid.UUID(banco)


class CandidaturaNaFila(BaseModel):
    id: UUID
    cliente: str  # só o nome (RNF-13)
    salario_validado: int | None
    kixikila_id: UUID
    referencia: str
    banco_criador: str
    nivel: NivelMercado
    meses: int
    contribuicao_mensal: int
    # Regra 6.3, em todos os bancos e já com esta candidatura enquanto está viva; só o
    # total, sem dizer em que bancos (B05).
    compromisso_global: int
    limite: int | None  # min(L) × S, com os níveis em que o cliente já participa
    prazo: datetime
    estado: str
    motivo_codigo: str | None
    decidido_em: datetime | None


async def _fila(
    session: AsyncSession, banco_id: uuid.UUID, participacoes: list[service.Participacao]
) -> list[CandidaturaNaFila]:
    utilizadores = {p.utilizador_id for p in participacoes}
    nomes = await identidade.nomes_dos_participantes(session, utilizadores)
    salarios = await salarios_vigentes(session, utilizadores, banco_id)
    compromissos = await service.compromissos_globais(session, utilizadores)
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    bancos = await nomes_dos_bancos(session, {k.banco_criador_id for k in kixikilas.values()})
    agora = datetime.now(UTC)
    fila = []
    for p in participacoes:
        k = kixikilas[p.kixikila_id]
        nivel = NivelMercado(k.nivel)
        salario = salarios.get(p.utilizador_id)
        compromisso = compromissos.get(p.utilizador_id, service.Compromisso())
        fila.append(
            CandidaturaNaFila(
                id=p.id,
                cliente=nomes.get(p.utilizador_id, ""),
                salario_validado=salario,
                kixikila_id=k.id,
                referencia=k.referencia,
                banco_criador=bancos.get(k.banco_criador_id, ""),
                nivel=nivel,
                meses=k.participantes,
                contribuicao_mensal=k.contribuicao_mensal,
                compromisso_global=compromisso.total,
                limite=capacidade_no_nivel(salario, nivel, compromisso.niveis) if salario else None,
                prazo=p.analise_ate,
                estado=service.estado_efetivo(p, agora),
                motivo_codigo=p.motivo_codigo,
                decidido_em=p.decidido_em,
            )
        )
    return fila


@router.get("/banco/candidaturas")
async def fila_candidaturas(
    user: Annotated[dict[str, Any], Depends(_banco)],
    session: Sessao,
    filtro: Literal["pendentes", "decididas"] = "pendentes",
    pagina: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> list[CandidaturaNaFila]:
    """RF-BKO-01, B05: só os clientes do banco do operador (TC-17), pendentes pelo prazo."""
    banco = _banco_do(user)
    return await _fila(
        session, banco, await service.listar_para_banco(session, banco, filtro, pagina)
    )


@router.post("/banco/candidaturas/{candidatura_id}/decisao")
async def decidir_candidatura(
    candidatura_id: UUID,
    decisao: DecisaoCandidatura,
    user: Annotated[dict[str, Any], Depends(_banco)],
    session: Sessao,
    redis: RedisDep,
) -> CandidaturaNaFila:
    """RF-CAN-04, B05 e B06. A última vaga aprovada sorteia a ordem (RF-ORD-01)."""
    await limitar(redis, f"decisoes:{user['sub']}", parametros_ordem().decisoes_por_minuto, 60)
    banco = _banco_do(user)
    participacao = await service.decidir(
        session,
        banco_id=banco,
        operador_id=uuid.UUID(user["sub"]),
        participacao_id=candidatura_id,
        aprovado=decisao.aprovado,
        motivo_codigo=decisao.motivo_codigo,
        mensagem=decisao.mensagem,
    )
    [linha] = await _fila(session, banco, [participacao])
    return linha


# --- B02: painel do banco --------------------------------------------------------------------


class Prazo(BaseModel):
    tipo: Literal["validacao", "candidatura"]
    id: UUID
    cliente: str
    referencia: str | None  # a kixikila, nas candidaturas
    pedido_em: datetime
    prazo: date


class ContribuicoesDoMes(BaseModel):
    """RF-BKO-02: as contribuições dos clientes do banco nos ciclos com D0 neste mês."""

    total: int
    creditadas: int
    em_falta: int  # pendentes com o D0 já passado, ou recusadas
    valor: int  # cêntimos


class ProximoCicloBanco(BaseModel):
    ciclo_id: UUID
    kixikila_id: UUID
    referencia: str
    numero: int
    data_instrucao: date  # D−5
    data_liquidacao: date  # D0
    estado: str
    contribuicoes: int  # dos clientes deste banco
    valor: int  # cêntimos


class PainelBanco(BaseModel):
    validacoes_pendentes: int
    candidaturas_pendentes: int
    clientes_ativos: int  # com participação aprovada, com mandato ou ativa
    prazos: list[Prazo]  # os mais curtos primeiro
    contribuicoes_mes: ContribuicoesDoMes  # S4
    proximo_ciclo: ProximoCicloBanco | None  # S4


@router.get("/banco/painel")
async def painel_banco(
    user: Annotated[dict[str, Any], Depends(_banco)], session: Sessao
) -> PainelBanco:
    """B02: filas, prazos, as contribuições do mês e o próximo ciclo (RF-BKO-02), só com os
    clientes do banco (TC-17). O relatório é do RF-BKO-05. Caminho novo."""
    banco = _banco_do(user)
    validacoes, urgentes = await validacoes_pendentes(session, banco)
    candidaturas_pendentes, clientes = await service.contagens_do_banco(session, banco)
    candidaturas = (await service.listar_para_banco(session, banco, "pendentes"))[:5]
    agora = datetime.now(UTC)
    candidaturas = [p for p in candidaturas if p.analise_ate >= agora]
    nomes = await identidade.nomes_dos_participantes(
        session, {v.utilizador_id for v in urgentes} | {p.utilizador_id for p in candidaturas}
    )
    clientes_em_curso = await service.participacoes_do_banco(session, banco)
    por_kixikila: dict[uuid.UUID, int] = {}
    for p in clientes_em_curso:
        por_kixikila[p.kixikila_id] = por_kixikila.get(p.kixikila_id, 0) + 1
    kixikilas = await mercado.por_ids(
        session, {p.kixikila_id for p in candidaturas} | set(por_kixikila)
    )
    zona = ZoneInfo(get_settings().fuso_horario)
    prazos = [
        Prazo(
            tipo="validacao",
            id=v.id,
            cliente=nomes.get(v.utilizador_id, ""),
            referencia=None,
            pedido_em=v.criado_em,
            prazo=v.prazo_decisao,
        )
        for v in urgentes
    ] + [
        Prazo(
            tipo="candidatura",
            id=p.id,
            cliente=nomes.get(p.utilizador_id, ""),
            referencia=kixikilas[p.kixikila_id].referencia,
            pedido_em=p.criado_em,
            prazo=p.analise_ate.astimezone(zona).date(),
        )
        for p in candidaturas
    ]
    prazos.sort(key=lambda x: (x.prazo, x.pedido_em))
    resumo = await liquidacao.resumo_do_banco(session, banco, set(por_kixikila), mercado.hoje())
    proximo = None
    if resumo.proximo is not None:
        k = kixikilas[resumo.proximo.kixikila_id]
        n = por_kixikila.get(k.id, 0)
        proximo = ProximoCicloBanco(
            ciclo_id=resumo.proximo.ciclo_id,
            kixikila_id=k.id,
            referencia=k.referencia,
            numero=resumo.proximo.numero,
            data_instrucao=resumo.proximo.data_instrucao,
            data_liquidacao=resumo.proximo.data_liquidacao,
            estado=resumo.proximo.estado,
            contribuicoes=n,
            valor=n * k.contribuicao_mensal,
        )
    return PainelBanco(
        validacoes_pendentes=validacoes,
        candidaturas_pendentes=candidaturas_pendentes,
        clientes_ativos=clientes,
        prazos=prazos[:5],
        contribuicoes_mes=ContribuicoesDoMes(
            total=resumo.contribuicoes_mes,
            creditadas=resumo.creditadas_mes,
            em_falta=resumo.em_falta_mes,
            valor=resumo.valor_mes,
        ),
        proximo_ciclo=proximo,
    )
