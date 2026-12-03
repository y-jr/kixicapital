"""Mercado e kixikilas (RF-MKT-01 a 06)."""

import uuid
from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core import cursor
from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.elegibilidade.service import tetos_compativeis, verificar_candidatura
from kixi.modules.faturacao import service as faturacao
from kixi.modules.identidade.service import nomes_dos_participantes
from kixi.modules.liquidacao.service import (
    ciclos_da_kixikila,
    liquido_do_beneficiario,
    simular_ciclo,
    utilizadores_com_incumprimento,
)
from kixi.modules.mercado import service
from kixi.modules.onboarding.service import nomes_dos_bancos, salario_validado_vigente
from kixi.modules.parametros.service import NivelMercado

router = APIRouter(tags=["mercado"])
Participante = Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))]
OperadorKixi = Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class KixikilaResumo(BaseModel):
    id: UUID
    referencia: str
    banco_criador: str
    nivel: NivelMercado
    contribuicao_mensal: int  # cêntimos
    participantes: int
    vagas: int
    duracao_meses: int
    data_inicio: date
    data_fim: date
    candidaturas_ate: date
    recebes: int  # cabeça − 1% (regra 6.1)
    compativel: bool
    motivo_bloqueio: str | None = None  # RF-MKT-05
    capacidade_disponivel: int  # min(L) × S − G, antes de te candidatares (regra 6.3)
    minha_candidatura: UUID | None = None
    minha_candidatura_estado: str | None = None
    # Regra 6.4: SHA-256 do segredo do sorteio, publicado antes do sorteio (revisão S3).
    compromisso_sorteio: str | None = None


async def _resumos(
    session: AsyncSession, utilizador_id: uuid.UUID, kixikilas: list[service.Kixikila]
) -> list[KixikilaResumo]:
    """Junta as vagas (candidaturas) e a compatibilidade (elegibilidade) a cada kixikila."""
    ids = [k.id for k in kixikilas]
    ocupadas = await candidaturas.ocupacao(session, ids)
    minhas = await candidaturas.participacoes_vivas_de(session, utilizador_id, ids)
    bancos = await nomes_dos_bancos(session, {k.banco_criador_id for k in kixikilas})
    salario = await salario_validado_vigente(session, utilizador_id)
    compromisso = await candidaturas.compromisso_global(session, utilizador_id)
    incumprimento = bool(await utilizadores_com_incumprimento(session, {utilizador_id}))
    # Regra 6.6: com a taxa anual em atraso, nenhuma kixikila é compatível.
    taxa_em_atraso = await faturacao.taxa_anual_em_atraso(session, utilizador_id)
    resumos = []
    for k in kixikilas:
        # Regra 6.3: min(L) entre o nível desta kixikila e os níveis em que já participa.
        resultado = verificar_candidatura(
            salario_validado=salario,
            compromisso_atual=compromisso.total,
            contribuicao=k.contribuicao_mensal,
            nivel=NivelMercado(k.nivel),
            niveis_atuais=compromisso.niveis,
            incumprimento_reportado=incumprimento,
            taxa_anual_em_atraso=taxa_em_atraso,
        )
        minha = minhas.get(k.id)
        resumos.append(
            KixikilaResumo(
                id=k.id,
                referencia=k.referencia,
                banco_criador=bancos.get(k.banco_criador_id, ""),
                nivel=NivelMercado(k.nivel),
                contribuicao_mensal=k.contribuicao_mensal,
                participantes=k.participantes,
                vagas=max(k.participantes - ocupadas.get(k.id, 0), 0),
                duracao_meses=k.participantes,
                data_inicio=k.data_inicio,
                data_fim=service.data_fim(k),
                candidaturas_ate=k.candidaturas_ate,
                recebes=liquido_do_beneficiario(k.contribuicao_mensal, k.participantes),
                compativel=resultado.elegivel,
                motivo_bloqueio=resultado.motivo.value if resultado.motivo else None,
                capacidade_disponivel=resultado.capacidade_disponivel,
                minha_candidatura=minha.id if minha else None,
                minha_candidatura_estado=minha.estado if minha else None,
                compromisso_sorteio=k.compromisso_sorteio,
            )
        )
    return resumos


class PaginaKixikilas(BaseModel):
    """RNF-16: o mercado vem por páginas. `proximo_cursor` é o cursor opaco da página seguinte
    (a passar em `cursor`), ou null na última."""

    itens: list[KixikilaResumo]
    proximo_cursor: str | None


# Tamanho da página do ecrã 07 (técnico, não é uma regra de negócio): 30 cartões ficam bem
# abaixo dos 300 KB do RNF-16 (TC-24).
_POR_PAGINA = 30
_MAXIMO_POR_PAGINA = 100
_CONTEXTO_CURSOR = "mercado"


def _ler_cursor(texto: str) -> tuple[date, UUID]:
    data, ident = cursor.ler(_CONTEXTO_CURSOR, texto, 2)
    try:
        return date.fromisoformat(data), UUID(ident)
    except ValueError:
        raise service.ErroNegocio("cursor_invalido", "Cursor inválido.", status=400) from None


@router.get("/kixikilas")
async def listar(
    user: Participante,
    session: Sessao,
    nivel: NivelMercado | None = None,
    banco: UUID | None = None,
    compativeis: bool = Query(False),
    limite: Annotated[int, Query(ge=1, le=_MAXIMO_POR_PAGINA)] = _POR_PAGINA,
    cursor_pagina: Annotated[str | None, Query(alias="cursor", max_length=200)] = None,
) -> PaginaKixikilas:
    """RF-MKT-03/04/05 (ecrãs 07 e 19): publicadas com vagas (ou onde já tens candidatura),
    com o motivo quando não é compatível, por páginas (RNF-16). Os filtros aplicam-se antes
    de paginar. Sem validação, tudo aparece bloqueado (`sem_salario_validado`, a
    confirmar)."""
    utilizador_id = uuid.UUID(user["sub"])
    tetos = None
    if compativeis:
        compromisso = await candidaturas.compromisso_global(session, utilizador_id)
        tetos = tetos_compativeis(
            salario_validado=await salario_validado_vigente(session, utilizador_id),
            compromisso_atual=compromisso.total,
            niveis_atuais=compromisso.niveis,
            incumprimento_reportado=bool(
                await utilizadores_com_incumprimento(session, {utilizador_id})
            ),
            taxa_anual_em_atraso=await faturacao.taxa_anual_em_atraso(session, utilizador_id),
        )
    pagina = await service.pagina_do_mercado(
        session,
        service.FiltroMercado(
            nivel=nivel,
            banco_id=banco,
            tetos=tetos,
            visivel=candidaturas.condicao_com_vaga_ou_minha(utilizador_id),
        ),
        limite=limite,
        depois_de=_ler_cursor(cursor_pagina) if cursor_pagina else None,
    )
    return PaginaKixikilas(
        itens=await _resumos(session, utilizador_id, pagina.kixikilas),
        proximo_cursor=None
        if pagina.seguinte is None
        else cursor.codificar(
            _CONTEXTO_CURSOR, [pagina.seguinte[0].isoformat(), str(pagina.seguinte[1])]
        ),
    )


@router.get("/kixikilas/{kixikila_id}")
async def detalhe(kixikila_id: UUID, user: Participante, session: Sessao) -> KixikilaResumo:
    """Ecrã 08. Só kixikilas visíveis no mercado (as outras dão 404)."""
    kixikila = await service.obter(session, kixikila_id)
    if kixikila.estado != "publicada":
        raise service.ErroNegocio("nao_encontrado", "Kixikila não encontrada.", status=404)
    [resumo] = await _resumos(session, uuid.UUID(user["sub"]), [kixikila])
    return resumo


# --- Backoffice (O02, O03) --------------------------------------------------------------------


class NovaKixikila(BaseModel):
    banco_criador_id: UUID
    nivel: NivelMercado
    contribuicao_mensal: int = Field(gt=0, le=10**12)  # cêntimos
    participantes: int = Field(ge=2, le=12)  # o limite real vem dos parâmetros
    data_inicio: date
    candidaturas_ate: date
    # S4 (regra 6.2): o dia já não se escolhe; é o D-salário do banco criador.


class KixikilaAdmin(BaseModel):
    id: UUID
    referencia: str
    banco_criador_id: UUID
    banco_criador: str
    nivel: NivelMercado
    contribuicao_mensal: int
    participantes: int
    candidaturas: int  # vivas
    data_inicio: date
    candidaturas_ate: date
    dia_salario: int  # D-salário do banco criador; D0 = este dia + 2 dias úteis (regra 6.2)
    estado: str
    criada_por: UUID
    publicada_por: UUID | None
    criado_em: datetime
    motivo_cancelamento: str | None
    # RF-ORD-04: publicada com o prazo das candidaturas passado (sem encher, ou cheia tarde
    # demais para o primeiro D−5), ou com a ordem definida e o prazo dos mandatos passado:
    # o operador adia ou cancela.
    precisa_decisao: bool
    mandatos_ate: date | None


async def _admin(session: AsyncSession, kixikilas: list[service.Kixikila]) -> list[KixikilaAdmin]:
    ocupadas = await candidaturas.ocupacao(session, [k.id for k in kixikilas])
    bancos = await nomes_dos_bancos(session, {k.banco_criador_id for k in kixikilas})
    hoje = service.hoje()
    return [
        KixikilaAdmin(
            id=k.id,
            referencia=k.referencia,
            banco_criador_id=k.banco_criador_id,
            banco_criador=bancos.get(k.banco_criador_id, ""),
            nivel=NivelMercado(k.nivel),
            contribuicao_mensal=k.contribuicao_mensal,
            participantes=k.participantes,
            candidaturas=ocupadas.get(k.id, 0),
            data_inicio=k.data_inicio,
            candidaturas_ate=k.candidaturas_ate,
            dia_salario=k.dia_salario,
            estado=k.estado,
            criada_por=k.criada_por,
            publicada_por=k.publicada_por,
            criado_em=k.criado_em,
            motivo_cancelamento=k.motivo_cancelamento,
            precisa_decisao=(k.estado == "publicada" and k.candidaturas_ate < hoje)
            or (
                k.estado == "ordem_definida"
                and k.mandatos_ate is not None
                and k.mandatos_ate < hoje
            ),
            mandatos_ate=k.mandatos_ate,
        )
        for k in kixikilas
    ]


@router.get("/admin/kixikilas")
async def listar_admin(
    user: OperadorKixi, session: Sessao, estado: str | None = None
) -> list[KixikilaAdmin]:
    """O02 · Kixikilas. Caminho novo (não está na secção 11)."""
    return await _admin(session, await service.listar_admin(session, estado))


class Simulacao(BaseModel):
    cabeca: int
    comissao: int
    parte_kixi: int  # K, com o IVA incluído (regra 6.1)
    parte_bancos: int
    liquido_beneficiario: int
    iva: int  # IVA contido em K: round(K × 14/114) (questão 10)
    receita_kixi: int  # K − IVA


@router.get("/admin/kixikilas/simulacao")
async def simular(
    user: OperadorKixi,
    contribuicao_mensal: Annotated[int, Query(gt=0, le=10**12)],
    participantes: Annotated[int, Query(ge=2, le=12)],
) -> Simulacao:
    """O03 · pré-visualização do ciclo (regra 6.1), com as percentagens dos parâmetros
    (regra 8: não ficam escritas na app). Caminho novo."""
    return Simulacao(**asdict(simular_ciclo(contribuicao_mensal, participantes)))


@router.post("/admin/kixikilas", status_code=status.HTTP_201_CREATED)
async def criar(nova: NovaKixikila, user: OperadorKixi, session: Sessao) -> KixikilaAdmin:
    """RF-MKT-01, O03: cria em rascunho. Sem dinheiro envolvido: sem Idempotency-Key."""
    kixikila = await service.criar(
        session,
        uuid.UUID(user["sub"]),
        service.DadosKixikila(
            banco_criador_id=nova.banco_criador_id,
            nivel=nova.nivel,
            contribuicao_mensal=nova.contribuicao_mensal,
            participantes=nova.participantes,
            data_inicio=nova.data_inicio,
            candidaturas_ate=nova.candidaturas_ate,
        ),
    )
    [admin] = await _admin(session, [kixikila])
    return admin


@router.post("/admin/kixikilas/{kixikila_id}/publicar")
async def publicar(kixikila_id: UUID, user: OperadorKixi, session: Sessao) -> KixikilaAdmin:
    """RF-MKT-02: quem cria não pode publicar (quatro olhos)."""
    kixikila = await service.publicar(session, kixikila_id, uuid.UUID(user["sub"]))
    [admin] = await _admin(session, [kixikila])
    return admin


class Cancelamento(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


@router.post("/admin/kixikilas/{kixikila_id}/cancelar")
async def cancelar(
    kixikila_id: UUID, pedido: Cancelamento, user: OperadorKixi, session: Sessao
) -> KixikilaAdmin:
    """RF-MKT-06: liberta as candidaturas e as reservas na mesma transação. O aviso aos
    candidatos é do RF-NOT (S5)."""
    kixikila = await candidaturas.cancelar_kixikila(
        session, kixikila_id, uuid.UUID(user["sub"]), pedido.motivo
    )
    [admin] = await _admin(session, [kixikila])
    return admin


class Adiamento(BaseModel):
    data_inicio: date
    candidaturas_ate: date
    motivo: str = Field(min_length=3, max_length=500)


@router.post("/admin/kixikilas/{kixikila_id}/adiar")
async def adiar(
    kixikila_id: UUID, pedido: Adiamento, user: OperadorKixi, session: Sessao
) -> KixikilaAdmin:
    """RF-ORD-04: a kixikila não encheu e o operador dá-lhe mais tempo (a alternativa é
    cancelar). Caminho novo (a secção 11 não tem nenhum para adiar)."""
    kixikila = await candidaturas.adiar_kixikila(
        session,
        kixikila_id,
        data_inicio=pedido.data_inicio,
        candidaturas_ate=pedido.candidaturas_ate,
        motivo=pedido.motivo,
    )
    [admin] = await _admin(session, [kixikila])
    return admin


# --- O04: ordem sorteada -----------------------------------------------------------------------


class LinhaDaOrdem(BaseModel):
    posicao: int
    recebe_em: date  # D0, já em dia útil (RF-ORD-02)
    participante: str
    banco: str
    preferencias: list[int]
    escolha: int | None  # 1 = 1.ª escolha; None = nenhuma das escolhidas estava livre
    mandato: str  # por_assinar | aceite


class OrdemKixikila(BaseModel):
    kixikila: KixikilaAdmin
    fechada_em: date
    # Regra 6.4: o compromisso publicado antes, o segredo revelado agora e a semente
    # SHA-256(referência | fecho | segredo); qualquer pessoa pode verificar.
    compromisso: str
    segredo: str
    semente: str
    assinar_ate: date | None  # prazo dos mandatos
    ordem_sorteio: list[str]  # nomes, pela ordem do sorteio
    linhas: list[LinhaDaOrdem]
    mandatos_aceites: int
    bancos: dict[str, int]  # banco -> participantes
    comissao_bancos_por_ciclo: int  # a dividir pelos bancos envolvidos (regra 6.1)


@router.get("/admin/kixikilas/{kixikila_id}/ordem")
async def ordem(kixikila_id: UUID, user: OperadorKixi, session: Sessao) -> OrdemKixikila:
    """O04: posições, datas, preferências, mandatos e os dados do sorteio. Caminho novo."""
    kixikila = await service.obter(session, kixikila_id)
    if kixikila.estado not in service.ESTADOS_COM_ORDEM or kixikila.semente_sorteio is None:
        raise service.ErroNegocio("sem_ordem", "Esta kixikila ainda não tem ordem.", status=409)
    participacoes = await candidaturas.ordenadas_da_kixikila(session, kixikila_id)
    ciclos = {c.beneficiario_id: c for c in await ciclos_da_kixikila(session, kixikila_id)}
    nomes = await nomes_dos_participantes(session, {p.utilizador_id for p in participacoes})
    bancos = await nomes_dos_bancos(session, {p.banco_id for p in participacoes})
    por_id = {p.id: p for p in participacoes}
    contagem: dict[str, int] = {}
    for p in participacoes:
        contagem[bancos.get(p.banco_id, "")] = contagem.get(bancos.get(p.banco_id, ""), 0) + 1
    [admin] = await _admin(session, [kixikila])
    return OrdemKixikila(
        kixikila=admin,
        fechada_em=kixikila.fechada_em,
        compromisso=kixikila.compromisso_sorteio or "",
        segredo=service.segredo_do_sorteio(kixikila),
        semente=kixikila.semente_sorteio,
        assinar_ate=kixikila.mandatos_ate,
        ordem_sorteio=[
            nomes.get(por_id[i].utilizador_id, "") for i in kixikila.ordem_sorteio or []
        ],
        linhas=[
            LinhaDaOrdem(
                posicao=p.posicao,
                recebe_em=ciclos[p.id].data_liquidacao,
                participante=nomes.get(p.utilizador_id, ""),
                banco=bancos.get(p.banco_id, ""),
                preferencias=list(p.preferencias),
                escolha=candidaturas.escolha_satisfeita(p),
                mandato="por_assinar" if p.mandato_aceite_em is None else "aceite",
            )
            for p in participacoes
        ],
        mandatos_aceites=sum(p.mandato_aceite_em is not None for p in participacoes),
        bancos=contagem,
        comissao_bancos_por_ciclo=simular_ciclo(
            kixikila.contribuicao_mensal, kixikila.participantes
        ).parte_bancos,
    )


class Reproducao(BaseModel):
    coincide: bool
    semente: str
    segredo: str


@router.get("/admin/kixikilas/{kixikila_id}/ordem/reproducao")
async def reproduzir(kixikila_id: UUID, user: OperadorKixi, session: Sessao) -> Reproducao:
    """O04 · "Reproduzir sorteio" (regra 6.4.4): volta a correr o sorteio a partir da
    semente e compara com o que ficou gravado. Só lê. Caminho novo."""
    resultado = await candidaturas.reproduzir_ordem(
        session, await service.obter(session, kixikila_id)
    )
    return Reproducao(
        coincide=resultado.coincide, semente=resultado.semente, segredo=resultado.segredo
    )
