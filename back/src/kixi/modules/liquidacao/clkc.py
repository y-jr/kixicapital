"""CLKC: cobrança, reconciliação, liquidação, pagamentos, repartição e exceções.

RF-LIQ-01 a 07, RF-RAZ-05, regras 6.1, 6.2 e 6.5, secções 10.3 e 12.

Ficheiro interno do módulo: os outros módulos usam-no por `liquidacao/service.py`.

**Idempotência (RF-LIQ-06).** Cada passo pode correr duas vezes (tarefas Celery com
`acks_late`) sem criar movimentos:

- o razão é idempotente pela chave da transação (`lancamentos.py`);
- cada instrução tem uma chave semântica única entre as não revogadas (`instrucao.chave`);
- cada contribuição é única por (ciclo, participação);
- cada ficheiro de retorno é único pelo SHA-256; cada referência só se reconcilia uma vez;
- cada exceção tem uma chave única entre as não resolvidas.

**Regeneração.** Um job gera o que falta: a cobrança (D−5) das contribuições sem instrução
ativa, o pagamento (D0) dos ciclos liquidados sem instrução ativa e a repartição do mês
sem instrução ativa. Um lote recusado pelo Financeiro ou rejeitado pelo gateway revoga as
suas instruções, o que liberta as chaves: o job seguinte gera um lote novo, com referências
novas (a referência é única para sempre, o banco nunca recebe a mesma duas vezes). Um
pagamento recusado pelo banco só se repete quando o Financeiro resolve a exceção.

**Bloqueios**, pela ordem de sempre (S3): kixikila FOR UPDATE → ciclo → contribuições e
instruções. Num ficheiro com várias kixikilas, por ordem de id.

**Transações.** Uma por unidade de trabalho, com commit no fim; a fila só recebe depois do
commit (o gateway pode responder antes de o lote existir se for ao contrário).
"""

import base64
import hashlib
import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, func, literal, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import CONTA_KIXI, get_settings, ler_contas_destino
from kixi.core import envelope as env
from kixi.core import metricas
from kixi.core.contexto import contexto_atual
from kixi.core.excecoes import ErroNegocio
from kixi.core.fila import FILA_GATEWAY, Fila
from kixi.core.ids import uuid7
from kixi.modules.auditoria.service import com_acao
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.faturacao import service as faturacao
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import lancamentos
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.domain import calcular_liquidacao
from kixi.modules.liquidacao.models import (
    TIPOS_COM_APROVACAO,
    TIPOS_EXCECAO,
    Ciclo,
    Contribuicao,
    Excecao,
    ExcecaoEvento,
    ExtratoFlg,
    FicheiroBancario,
    Instrucao,
    Lote,
    VerificacaoRazao,
)
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import (
    parametros_financeiros,
    parametros_financeiros_da_versao,
    parametros_liquidacao,
    parametros_taxa_anual,
)
from kixi.modules.razao import service as razao
from kixi.modules.razao.domain import TipoConta

_log = logging.getLogger("kixi.clkc")

# Contrato da fila (docs/contrato-fila-gateway.md): nomes das tarefas e dos AAD.
TAREFA_ENVIAR_LOTE = "gateway.enviar_lote"
AAD_ENVIAR_LOTE = "enviar_lote"
AAD_REGISTAR_ENVIO = "registar_envio"
AAD_IMPORTAR_RETORNO = "importar_retorno"
AAD_IMPORTAR_EXTRATO = "importar_extrato"
# Tipos de lote do contrato v1. A taxa anual (RF-FAT-01, S5) não tem lote próprio: vai como
# débito `taxa_anual` no lote de cobrança do banco do participante, e o tipo `taxas` fica
# por usar (o contrato da fila e o gateway não mudam).
_TIPOS_NO_CONTRATO = ("contribuicoes", "pagamentos", "comissoes", "receita")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CODIGO_CURTO = re.compile(r"[A-Za-z0-9_.:-]{1,40}")
_ATIVAS = ("pendente", "enviada", "executada", "recusada")  # instruções não revogadas
CONTA_DEV = "000000000000000000000"  # conta fictícia de dev para comissões e receita

JOB_COBRANCA = "gerar_lotes_cobranca"
JOB_D0 = "liquidar_ciclos_d0"
JOB_REPARTICAO = "reparticao_mensal"


def _agora() -> datetime:
    return datetime.now(UTC)


def _ator() -> str:
    contexto = contexto_atual()
    return contexto.ator if contexto else "sistema"


def nova_referencia() -> str:
    """`KX` + base32 do UUIDv7: 28 caracteres `[A-Z2-7]`, única para sempre (contrato)."""
    return "KX" + base64.b32encode(uuid7().bytes).decode("ascii").rstrip("=")


def _nao_encontrado(o_que: str) -> ErroNegocio:
    return ErroNegocio("nao_encontrado", f"{o_que} não encontrado.", status=404)


# --- Exceções (regra 6.5, O07) ----------------------------------------------------------------


async def _evento(
    session: AsyncSession, excecao_id: uuid.UUID, evento: str, nota: str | None = None
) -> None:
    session.add(ExcecaoEvento(excecao_id=excecao_id, evento=evento, ator=_ator(), nota=nota))
    await session.flush()


async def abrir_excecao(
    session: AsyncSession,
    *,
    tipo: str,
    chave: str,
    banco_id: uuid.UUID | None = None,
    ciclo_id: uuid.UUID | None = None,
    contribuicao_id: uuid.UUID | None = None,
    lote_id: uuid.UUID | None = None,
    ficheiro_id: uuid.UUID | None = None,
    instrucao_id: uuid.UUID | None = None,
    utilizador_id: uuid.UUID | None = None,
    detalhe: str | None = None,
    aberta_por: uuid.UUID | None = None,
) -> Excecao:
    """Abre a exceção, ou devolve a que já está aberta com a mesma chave. **Sem commit.**
    Uma exceção nova fica num log estruturado sem dados pessoais e avisa por e-mail
    (`_avisar_excecao`, RF-NOT) o Financeiro e o banco responsável, na mesma transação."""
    novo_id = uuid7()
    async with com_acao(session, "abrir_excecao"):
        inserido = await session.scalar(
            pg_insert(Excecao)
            .values(
                id=novo_id,
                tipo=tipo,
                estado="aberta",
                chave=chave[:160],
                banco_id=banco_id,
                ciclo_id=ciclo_id,
                contribuicao_id=contribuicao_id,
                lote_id=lote_id,
                ficheiro_id=ficheiro_id,
                instrucao_id=instrucao_id,
                utilizador_id=utilizador_id,
                detalhe=detalhe[:200] if detalhe else None,
                resolucao_automatica=False,
                aberta_por=aberta_por,
            )
            .on_conflict_do_nothing(
                index_elements=["chave"], index_where=text("estado <> 'resolvida'")
            )
            .returning(Excecao.id)
        )
        if inserido is not None:
            await _evento(session, novo_id, "aberta", detalhe)
    excecao = await session.scalar(
        select(Excecao)
        .where(Excecao.chave == chave[:160], Excecao.estado != "resolvida")
        .execution_options(populate_existing=True)
    )
    if excecao is None:  # pragma: no cover - só se a BD falhar
        raise RuntimeError("exceção por abrir")
    if inserido is not None:
        _log.warning(
            "excecao_aberta",
            extra={
                "tipo": tipo,
                "excecao_id": str(excecao.id),
                "banco_id": str(banco_id) if banco_id else None,
                "ciclo_id": str(ciclo_id) if ciclo_id else None,
            },
        )
        await _avisar_excecao(session, excecao)
    return excecao


# B5 (revisão S5): um código vindo de fora (gateway, banco) só vai para um aviso sem nada que
# pareça um dado pessoal: 9 ou mais algarismos (BI, NIF, conta, telefone), e-mail ou ligação.
_PARECE_PESSOAL = re.compile(r"\d(?:[\s.\-/:]?\d){8,}|@|https?:|www\.", re.IGNORECASE)


def _codigo_para_aviso(codigo: str | None) -> str | None:
    """O código de erro para os parâmetros de um aviso: curto (`_CODIGO_CURTO`) e sem nada
    que pareça um dado pessoal; senão `codigo_omitido`."""
    if codigo is None:
        return None
    if not _CODIGO_CURTO.fullmatch(codigo) or _PARECE_PESSOAL.search(codigo):
        return "codigo_omitido"
    return codigo


async def _notificar(session: AsyncSession, evento: str, **argumentos: Any) -> None:
    """B5 (revisão S5): um aviso nunca desfaz a operação financeira que o originou. Um
    parâmetro recusado pela minimização (`DadosInvalidos`, antes de qualquer escrita) fica
    num log estruturado, só com o evento e a referência (ids), e a operação continua."""
    try:
        await notificacoes.notificar(session, evento, **argumentos)
    except notificacoes.DadosInvalidos:
        _log.error(
            "notificacao_recusada",
            extra={"evento": evento, "referencia": str(argumentos.get("referencia", ""))[:120]},
        )


# O banco do participante também acompanha as obrigações (B07, B08): o analista recebe estas.
_EXCECOES_PARA_O_ANALISTA = ("contribuicao_em_falta",)


async def _avisar_excecao(session: AsyncSession, excecao: Excecao) -> None:
    """RF-NOT, regra 6.5: `excecao_aberta` (só e-mail, com o tipo, ids e a ligação ao
    portal) ao Financeiro e, se a exceção tem banco responsável, ao supervisor desse banco
    (e ao analista numa contribuição em falta). Um ficheiro rejeitado avisa com
    `ficheiro_invalido` (quem chama). Uma exceção aberta pelo próprio banco (incumprimento
    reportado) não volta ao banco. Idempotente pela exceção."""
    if excecao.tipo == "ficheiro_rejeitado":
        return
    destinos: list[tuple[str, uuid.UUID | None]] = [("kixi_financeiro", None)]
    if excecao.banco_id is not None and excecao.aberta_por is None:
        destinos.append(("banco_supervisor", excecao.banco_id))
        if excecao.tipo in _EXCECOES_PARA_O_ANALISTA:
            destinos.append(("banco_analista", excecao.banco_id))
    for destino in destinos:
        await _notificar(
            session,
            "excecao_aberta",
            referencia=f"excecao:{excecao.id}",
            dados={
                "tipo": excecao.tipo,
                "excecao_id": excecao.id,
                "ciclo_id": excecao.ciclo_id,
                "lote_id": excecao.lote_id,
            },
            destino_operadores=destino,
        )


async def _avisar_ficheiro_invalido(
    session: AsyncSession, ficheiro_id: uuid.UUID, erro: str | None, excecao: Excecao
) -> None:
    """RF-BAN-03, RF-NOT: um ficheiro (retorno ou extrato) rejeitado avisa o Financeiro."""
    await _notificar(
        session,
        "ficheiro_invalido",
        referencia=f"ficheiro:{ficheiro_id}",
        dados={
            "ficheiro_id": ficheiro_id,
            "erro": _codigo_para_aviso(erro),
            "excecao_id": excecao.id,
        },
        destino_operadores=("kixi_financeiro", None),
    )


_ID_SEGURO = re.compile(r"[^A-Za-z0-9-]")


async def _resolver_automaticamente(session: AsyncSession, excecao: Excecao, nota: str) -> None:
    async with com_acao(session, "resolver_excecao"):
        excecao.estado = "resolvida"
        excecao.resolvida_em = _agora()
        excecao.resolucao_automatica = True
        excecao.nota_resolucao = nota
        await session.flush()
        await _evento(session, excecao.id, "resolvida_auto", nota)


# --- Lotes e envio pela fila ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PorInstruir:
    tipo: str
    finalidade: str
    valor: int
    destino: str
    chave: str
    conta_bancaria_id: uuid.UUID | None = None
    banco_destino_id: uuid.UUID | None = None
    ciclo_id: uuid.UUID | None = None
    contribuicao_id: uuid.UUID | None = None
    participacao_id: uuid.UUID | None = None  # só para as verificações (não é coluna)
    recobranca: bool = False  # uma contribuição instruída de novo (M2)
    # Taxa anual (RF-FAT-01): a taxa e o número da tentativa (não são colunas da instrução;
    # a taxa guarda a instrução da última tentativa).
    taxa_id: uuid.UUID | None = None
    tentativa: int = 0


async def _criar_lote(
    session: AsyncSession,
    *,
    banco_id: uuid.UUID,
    tipo: str,
    data_valor: date,
    instrucoes: list[_PorInstruir],
    gerado_por_job: str | None = None,
    gerado_por_operador_id: uuid.UUID | None = None,
    sem_aprovacao: bool = False,
) -> Lote:
    """O lote e as instruções na mesma transação (o trigger confere o total no COMMIT).
    Só um lote de cobrança dentro do padrão nasce aprovado, sem aprovador (secção 12, a
    confirmar); os outros nascem por aprovar."""
    sem_aprovacao = (
        sem_aprovacao and tipo == "contribuicoes" and parametros_liquidacao().cobranca_sem_aprovacao
    )
    lote = Lote(
        banco_id=banco_id,
        tipo=tipo,
        estado="aprovado" if sem_aprovacao else "gerado",
        data_valor=data_valor,
        total=sum(i.valor for i in instrucoes),
        registos=len(instrucoes),
        gerado_por_job=gerado_por_job,
        gerado_por_operador_id=gerado_por_operador_id,
        aprovado_em=_agora() if sem_aprovacao else None,
    )
    async with com_acao(session, "gerar_lote"):
        session.add(lote)
        await session.flush()
        session.add_all(
            Instrucao(
                lote_id=lote.id,
                tipo=i.tipo,
                finalidade=i.finalidade,
                valor=i.valor,
                destino=i.destino,
                conta_bancaria_id=i.conta_bancaria_id,
                banco_destino_id=i.banco_destino_id,
                ciclo_id=i.ciclo_id,
                contribuicao_id=i.contribuicao_id,
                referencia=nova_referencia(),
                chave=i.chave,
                estado="pendente",
            )
            for i in instrucoes
        )
        await session.flush()
    return lote


def _contas_destino() -> dict[str, str]:
    """`KIXI_CONTAS_DESTINO` (esquema validado no arranque fora de dev, `config.py`).
    TODO(RF-BKO-03): passar para `parametros`, versionadas e com quatro olhos (O10)."""
    try:
        return ler_contas_destino(get_settings().contas_destino.get_secret_value())
    except ValueError:
        return {}


def _conta_destino(chave: str) -> str | None:
    """A conta da Kixi (`KIXI`) ou de um banco (o código) para as saídas do FLG. Segredo de
    configuração; a confirmar com o banco de custódia e com cada banco. Só em dev e sem
    nenhuma conta configurada se usa a conta fictícia; senão, uma conta em falta é None e o
    lote não se gera (M3)."""
    contas = _contas_destino()
    if chave in contas:
        return contas[chave]
    if get_settings().ambiente == "dev" and not contas:
        return CONTA_DEV
    return None


async def _envelope_do_lote(session: AsyncSession, lote: Lote) -> dict[str, Any]:
    """`gateway.enviar_lote` (contrato v1.1, expira em 2 h). As contas dos participantes só
    se decifram aqui."""
    instrucoes = list(
        (
            await session.scalars(
                select(Instrucao)
                .where(Instrucao.lote_id == lote.id, Instrucao.estado != "revogada")
                .order_by(Instrucao.referencia)
            )
        ).all()
    )
    bancos = await onboarding.bancos_por_ids(
        session, {lote.banco_id} | {i.banco_destino_id for i in instrucoes if i.banco_destino_id}
    )
    numeros = await identidade.numeros_de_conta(
        session, {i.conta_bancaria_id for i in instrucoes if i.conta_bancaria_id}
    )

    def conta(i: Instrucao) -> str:
        if i.conta_bancaria_id is not None:
            return numeros[i.conta_bancaria_id]
        codigo = bancos[i.banco_destino_id].codigo if i.banco_destino_id else CONTA_KIXI
        destino = _conta_destino(codigo)
        if destino is None:
            raise ErroNegocio("conta_destino_em_falta", "Falta a conta de destino.", 409)
        return destino

    dados = {
        "lote_id": str(lote.id),
        "banco": bancos[lote.banco_id].codigo,
        "tipo": lote.tipo,
        "data": lote.data_valor.isoformat(),
        "registos": [
            {"referencia": i.referencia, "tipo": i.tipo, "conta": conta(i), "valor": i.valor}
            for i in instrucoes
        ],
    }
    return env.selar(AAD_ENVIAR_LOTE, str(lote.id), dados, validade=env.VALIDADE_ENVIAR_LOTE)


async def enviar(session: AsyncSession, fila: Fila, lote_ids: list[uuid.UUID]) -> int:
    """Põe na fila os lotes aprovados (depois do commit). Uma falha na fila fica no log e o
    lote é reenviado por `enviar_lotes_aprovados` (o gateway é idempotente pelo lote_id)."""
    enviados = 0
    for lote_id in lote_ids:
        lote = await session.get(Lote, lote_id)
        if lote is None or lote.estado != "aprovado" or lote.tipo not in _TIPOS_NO_CONTRATO:
            continue
        try:
            fila.enviar(TAREFA_ENVIAR_LOTE, [await _envelope_do_lote(session, lote)], FILA_GATEWAY)
        except Exception:  # a fila (kombu/redis) tem muitos tipos de erro; nada de conteúdo
            _log.error("lote_por_enviar", extra={"lote_id": str(lote_id)})
            continue
        enviados += 1
    return enviados


async def enviar_lotes_aprovados(
    session: AsyncSession, fila: Fila, agora: datetime | None = None
) -> int:
    """Os lotes aprovados há algum tempo e sem confirmação do gateway voltam à fila."""
    limite = (agora or _agora()) - timedelta(minutes=parametros_liquidacao().reenvio_lote_minutos)
    ids = list(
        (
            await session.scalars(
                select(Lote.id).where(Lote.estado == "aprovado", Lote.aprovado_em < limite)
            )
        ).all()
    )
    return await enviar(session, fila, ids)


async def _revogar_pendentes(session: AsyncSession, lote_id: uuid.UUID) -> None:
    await session.execute(
        update(Instrucao)
        .where(Instrucao.lote_id == lote_id, Instrucao.estado == "pendente")
        .values(estado="revogada")
    )


async def _chaves_ativas(session: AsyncSession, chaves: set[str]) -> set[str]:
    ativas: set[str] = set()
    for bloco in _em_blocos(set(chaves)):
        ativas.update(
            await session.scalars(
                select(Instrucao.chave).where(
                    Instrucao.chave.in_(bloco), Instrucao.estado != "revogada"
                )
            )
        )
    return ativas


# --- RF-LIQ-01: cobrança em D−5 -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResultadoCobranca:
    lotes: list[uuid.UUID] = field(default_factory=list)
    contribuicoes: int = 0
    ciclos: int = 0
    enviados: int = 0


async def _cobrar_ciclo(
    session: AsyncSession, ciclo: Ciclo, contribuicao_mensal: int
) -> list[tuple[uuid.UUID, _PorInstruir]]:
    """Cria as contribuições do ciclo e devolve (banco do participante, instrução). Debita a
    conta gravada no mandato (M2), não a principal do momento."""
    por_instruir = []
    novas = []
    for p in await candidaturas.ativas_da_kixikila(session, ciclo.kixikila_id):
        if p.conta_bancaria_id is None:
            raise ErroNegocio("sem_conta", "Participante sem a conta do mandato.", 409)
        contribuicao = Contribuicao(
            id=uuid7(),  # já aqui, para a chave da instrução; um só INSERT por ciclo (RNF-02)
            ciclo_id=ciclo.id,
            participacao_id=p.id,
            utilizador_id=p.utilizador_id,
            banco_id=p.banco_id,
            valor=contribuicao_mensal,
            estado="pendente",
        )
        novas.append(contribuicao)
        por_instruir.append(
            (
                p.banco_id,
                _PorInstruir(
                    tipo="debito",
                    finalidade="contribuicao",
                    valor=contribuicao_mensal,
                    destino="participante",
                    conta_bancaria_id=p.conta_bancaria_id,
                    ciclo_id=ciclo.id,
                    contribuicao_id=contribuicao.id,
                    participacao_id=p.id,
                    chave=f"contrib:{contribuicao.id}",
                ),
            )
        )
    session.add_all(novas)
    await session.flush()
    return por_instruir


async def _recobrar(session: AsyncSession, ciclo: Ciclo) -> list[tuple[uuid.UUID, _PorInstruir]]:
    """Contribuições ainda por creditar cuja instrução foi revogada (lote rejeitado pelo
    gateway ou recusado): instrução nova, com referência nova e a mesma chave. É uma
    recobrança: o lote fica sempre por aprovar (M2)."""
    pendentes = list(
        (
            await session.scalars(
                select(Contribuicao).where(
                    Contribuicao.ciclo_id == ciclo.id, Contribuicao.estado != "creditada"
                )
            )
        ).all()
    )
    ativas = await _chaves_ativas(session, {f"contrib:{c.id}" for c in pendentes})
    em_falta = [c for c in pendentes if f"contrib:{c.id}" not in ativas]
    participacoes = await candidaturas.participacoes_por_ids(
        session, {c.participacao_id for c in em_falta}
    )
    por_instruir = []
    for c in em_falta:
        conta = participacoes[c.participacao_id].conta_bancaria_id
        if conta is None:
            raise ErroNegocio("sem_conta", "Participante sem a conta do mandato.", 409)
        por_instruir.append(
            (
                c.banco_id,
                _PorInstruir(
                    tipo="debito",
                    finalidade="contribuicao",
                    valor=c.valor,
                    destino="participante",
                    conta_bancaria_id=conta,
                    ciclo_id=ciclo.id,
                    contribuicao_id=c.id,
                    participacao_id=c.participacao_id,
                    chave=f"contrib:{c.id}",
                    recobranca=True,
                ),
            )
        )
    return por_instruir


async def _ciclos_por_recobrar(session: AsyncSession, ciclo_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Dos ciclos em cobrança ou suspensos, os que têm alguma contribuição por creditar sem
    instrução ativa (onde `_recobrar` teria trabalho), numa consulta por bloco. Leitura sem
    bloqueios, só para saltar cedo as kixikilas já tratadas na reexecução do job: as que
    ficam seguem o caminho com bloqueios, que volta a verificar tudo. Uma instrução revogada
    entre esta leitura e o fim do job é apanhada no job seguinte, como se tivesse sido
    revogada depois dele."""
    ativa = (
        select(Instrucao.id)
        .where(
            Instrucao.chave == literal("contrib:") + cast(Contribuicao.id, String),
            Instrucao.estado != "revogada",
        )
        .exists()
    )
    por_recobrar: set[uuid.UUID] = set()
    for bloco in _em_blocos(ciclo_ids):
        por_recobrar.update(
            await session.scalars(
                select(Contribuicao.ciclo_id)
                .where(
                    Contribuicao.ciclo_id.in_(bloco),
                    Contribuicao.estado != "creditada",
                    ~ativa,
                )
                .distinct()
            )
        )
    return por_recobrar


async def gerar_lotes_cobranca(
    session: AsyncSession, fila: Fila, hoje: date | None = None
) -> ResultadoCobranca:
    """RF-LIQ-01, job `gerar_lotes_cobranca`: para os ciclos agendados com o D−5 já
    chegado, de kixikilas ativas, cria as contribuições e uma instrução de débito por
    participante, num lote por banco do participante e por dia. O ciclo passa a
    `em_cobranca`. Um lote dentro do padrão sai sem aprovação (secção 12, a confirmar)
    logo depois do commit; um fora do padrão, ou uma recobrança (contribuições de um lote
    rejeitado ou revogado), fica por aprovar com `cobranca_fora_do_padrao` (M2).
    Idempotente: reexecutar não cria nada (contribuição única por ciclo e participação).
    Na reexecução, as kixikilas sem ciclo agendado e sem nada por recobrar saltam-se antes
    de qualquer bloqueio (`_ciclos_por_recobrar`)."""
    hoje = hoje or mercado.hoje()
    devidos = (
        await session.execute(
            select(Ciclo.id, Ciclo.kixikila_id, Ciclo.estado).where(
                (Ciclo.estado == "agendado") & (Ciclo.data_instrucao <= hoje)
                | (Ciclo.estado.in_(("em_cobranca", "suspenso")))
            )
        )
    ).all()
    por_recobrar = await _ciclos_por_recobrar(
        session, {ciclo_id for ciclo_id, _, estado in devidos if estado != "agendado"}
    )
    por_kixikila: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    com_trabalho: set[uuid.UUID] = set()
    for ciclo_id, kixikila_id, estado in devidos:
        por_kixikila[kixikila_id].append(ciclo_id)
        if estado == "agendado" or ciclo_id in por_recobrar:
            com_trabalho.add(kixikila_id)
    por_kixikila = {k: ids for k, ids in por_kixikila.items() if k in com_trabalho}
    kixikilas = await mercado.por_ids(session, set(por_kixikila))
    por_banco: dict[uuid.UUID, list[_PorInstruir]] = defaultdict(list)
    contribuicoes = ciclos = 0
    for kixikila_id in sorted(por_kixikila):
        if kixikilas[kixikila_id].estado not in ("ativa", "suspensa"):
            continue
        try:
            async with session.begin_nested():
                kixikila = await mercado.bloquear(session, kixikila_id)
                da_kixikila: list[tuple[uuid.UUID, _PorInstruir]] = []
                novos = 0
                for ciclo in await session.scalars(
                    select(Ciclo)
                    .where(Ciclo.id.in_(por_kixikila[kixikila_id]))
                    .order_by(Ciclo.numero)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ):
                    if ciclo.estado == "agendado" and kixikila.estado == "ativa":
                        async with com_acao(session, "gerar_cobranca"):
                            da_kixikila += await _cobrar_ciclo(
                                session, ciclo, kixikila.contribuicao_mensal
                            )
                            ciclo.estado = "em_cobranca"
                            await session.flush()
                        novos += 1
                    elif ciclo.estado in ("em_cobranca", "suspenso"):
                        da_kixikila += await _recobrar(session, ciclo)
        except ErroNegocio as erro:
            _log.error(
                "cobranca_por_gerar", extra={"kixikila_id": str(kixikila_id), "erro": erro.codigo}
            )
            continue
        for banco_id, instrucao in da_kixikila:
            por_banco[banco_id].append(instrucao)
        contribuicoes += len(da_kixikila)
        ciclos += novos
    for banco_id, taxa in await _taxas_a_cobrar(session, por_banco):
        por_banco[banco_id].append(taxa)
    lotes = []
    for banco_id, instrucoes in sorted(por_banco.items()):
        problemas = await _problemas_cobranca(session, banco_id, instrucoes, hoje)
        lote = await _criar_lote(
            session,
            banco_id=banco_id,
            tipo="contribuicoes",
            data_valor=hoje,
            instrucoes=instrucoes,
            gerado_por_job=JOB_COBRANCA,
            sem_aprovacao=not problemas,
        )
        await _ligar_taxas(session, lote.id, instrucoes)
        if problemas:
            await abrir_excecao(
                session,
                tipo="cobranca_fora_do_padrao",
                chave=f"cobranca:{lote.id}",
                banco_id=banco_id,
                lote_id=lote.id,
                detalhe=",".join(problemas),
            )
        lotes.append(lote.id)
    await session.commit()
    enviados = await enviar(session, fila, lotes)
    return ResultadoCobranca(lotes, contribuicoes, ciclos, enviados)


async def _taxas_a_cobrar(
    session: AsyncSession, por_banco: dict[uuid.UUID, list[_PorInstruir]]
) -> list[tuple[uuid.UUID, _PorInstruir]]:
    """RF-FAT-01, regra 6.6: a taxa anual `pendente` ou `falhou` de cada participante com uma
    contribuição nova neste D−5 vai no mesmo lote, como débito `taxa_anual` da conta do
    mandato dessa participação. Só com um mandato cujo texto autoriza **este valor** de taxa
    (M2: `ParametrosTaxaAnual.taxa_autorizada_por_versao`, a confirmar); sem ele, a taxa
    espera. Com contribuições em mais do que um banco, vai no primeiro (por id) que a
    autorize. Uma recobrança não leva a taxa (o lote já fica por aprovar).

    A tentativa é a seguinte depois de uma falha, ou a mesma se a última foi revogada sem
    resposta (lote recusado ou rejeitado); com a chave dessa tentativa ainda ativa, a taxa
    já está a caminho e não se repete (idempotente)."""
    novas = [i for ins in por_banco.values() for i in ins if not i.recobranca]
    participacoes = await candidaturas.participacoes_por_ids(
        session, {i.participacao_id for i in novas if i.participacao_id}
    )
    politica = parametros_taxa_anual()
    candidatas: dict[uuid.UUID, list[tuple[uuid.UUID, candidaturas.Participacao]]] = {}
    for banco_id in sorted(por_banco):
        for i in por_banco[banco_id]:
            p = participacoes.get(i.participacao_id) if i.participacao_id else None
            if (
                i.recobranca
                or i.finalidade != "contribuicao"
                or p is None
                or p.mandato_versao not in politica.versoes_mandato_com_taxa
                or p.conta_bancaria_id is None
            ):
                continue
            candidatas.setdefault(p.utilizador_id, []).append((banco_id, p))
    por_instruir = []
    for taxa in await faturacao.bloquear_cobraveis(session, set(candidatas)):
        escolha = next(
            (
                (banco_id, p)
                for banco_id, p in candidatas[taxa.utilizador_id]
                if politica.autoriza(p.mandato_versao, taxa.valor)
            ),
            None,
        )
        if escolha is None:  # nenhum mandato autoriza este valor: a taxa espera
            continue
        banco_id, p = escolha
        tentativa = faturacao.tentativa_a_instruir(taxa.tentativas, taxa.falhas)
        por_instruir.append(
            (
                banco_id,
                _PorInstruir(
                    tipo="debito",
                    finalidade="taxa_anual",
                    valor=taxa.valor,
                    destino="participante",
                    conta_bancaria_id=p.conta_bancaria_id,
                    participacao_id=p.id,
                    chave=faturacao.chave_instrucao(str(taxa.utilizador_id), taxa.ano, tentativa),
                    taxa_id=taxa.id,
                    tentativa=tentativa,
                ),
            )
        )
    a_caminho = await _chaves_ativas(session, {i.chave for _, i in por_instruir})
    return [(banco_id, i) for banco_id, i in por_instruir if i.chave not in a_caminho]


async def _ligar_taxas(
    session: AsyncSession, lote_id: uuid.UUID, instrucoes: list[_PorInstruir]
) -> None:
    """Cada taxa do lote fica com a instrução, a referência e a conta da sua tentativa (o
    comprovativo e o retorno do banco encontram-na por aqui). Na transação do lote."""
    taxas = {i.chave: i for i in instrucoes if i.taxa_id is not None}
    if not taxas:
        return
    bloqueadas = await faturacao.taxas_por_ids(session, {i.taxa_id for i in taxas.values()})
    for instrucao in await session.scalars(
        select(Instrucao).where(
            Instrucao.lote_id == lote_id,
            Instrucao.finalidade == "taxa_anual",
            Instrucao.estado != "revogada",
        )
    ):
        por_instruir = taxas[instrucao.chave]
        if instrucao.conta_bancaria_id is None or por_instruir.taxa_id is None:
            raise RuntimeError("débito da taxa anual sem conta")  # pragma: no cover - CHECK
        await faturacao.registar_tentativa(
            session,
            bloqueadas[por_instruir.taxa_id],
            tentativa=por_instruir.tentativa,
            instrucao_id=instrucao.id,
            referencia=instrucao.referencia,
            conta_bancaria_id=instrucao.conta_bancaria_id,
        )


# --- Contrato: registar_envio ---------------------------------------------------------------


def _instante(valor: object) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        instante = datetime.fromisoformat(valor)
    except ValueError:
        return None
    return instante if instante.tzinfo is not None else None


def _codigo(valor: object, omissao: str) -> str:
    """Códigos curtos vindos do gateway/banco: nada de texto livre na BD nem nos logs."""
    return valor if isinstance(valor, str) and _CODIGO_CURTO.fullmatch(valor) else omissao


def _texto(valor: object, maximo: int) -> str | None:
    return valor[:maximo] if isinstance(valor, str) and valor else None


async def registar_envio(session: AsyncSession, envelope: object) -> None:
    """`kixi.liquidacao.registar_envio` (contrato v1.1), pelo `resultado`:

    - `enviado`: grava o ficheiro e o lote passa a `enviado`;
    - `falhado` (o ficheiro nunca chegou ao banco): o lote fica `rejeitado`, as instruções
      são revogadas e o job seguinte pode gerar outro; abre `envio_falhado`;
    - `incerto`: o lote fica `envio_incerto`, abre `envio_incerto` e nada se regenera até
      um Financeiro decidir (`resolver_excecao` com `decisao`).

    Um recibo para um lote que já não o espera (recusado, rejeitado, por aprovar, ou com
    outro ficheiro) não passa despercebido: abre `envio_inesperado`. Repetir o mesmo recibo
    não muda nada. Uma mensagem inválida abre `mensagem_recusada`. Faz commit."""
    dados = await _abrir_mensagem(session, AAD_REGISTAR_ENVIO, envelope, "lote_id")
    if dados is None:
        return
    try:
        lote_id = uuid.UUID(str(dados["lote_id"]))
    except (KeyError, ValueError):
        await registar_mensagem_recusada(session, AAD_REGISTAR_ENVIO, envelope, "conteudo_invalido")
        return
    lote = await session.scalar(
        select(Lote)
        .where(Lote.id == lote_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if lote is None:
        await registar_mensagem_recusada(session, AAD_REGISTAR_ENVIO, envelope, "lote_desconhecido")
        return
    banco = (await onboarding.bancos_por_ids(session, {lote.banco_id}))[lote.banco_id]
    resultado = _resultado_do_envio(dados)
    sha256 = dados.get("sha256") if isinstance(dados.get("sha256"), str) else None

    async def inesperado(motivo: str) -> None:
        await abrir_excecao(
            session,
            tipo="envio_inesperado",
            chave=f"envio_inesperado:{lote.id}:{resultado}:{(sha256 or '-')[:16]}",
            banco_id=lote.banco_id,
            lote_id=lote.id,
            detalhe=f"{motivo};resultado={resultado}",
        )
        await session.commit()

    if dados.get("banco") != banco.codigo:
        await inesperado("banco_diferente")
        return
    if lote.estado in ("enviado", "concluido"):
        atual = await session.scalar(
            select(FicheiroBancario.sha256).where(FicheiroBancario.id == lote.ficheiro_id)
        )
        if resultado != "enviado" or (sha256 and atual and sha256 != atual):
            await inesperado("lote_ja_enviado")
        return  # o mesmo recibo outra vez (reenvio)
    if lote.estado == "envio_incerto":
        if resultado == "enviado" and sha256:
            # O gateway confirmou depois: o ficheiro está no banco.
            async with com_acao(session, "registar_envio"):
                ficheiro_id = await _ficheiro_de_envio(session, lote, dados, True, None)
                await _marcar_enviado(
                    session, lote, ficheiro_id, _instante(dados.get("enviado_em"))
                )
            for excecao in await session.scalars(
                select(Excecao).where(
                    Excecao.tipo == "envio_incerto",
                    Excecao.lote_id == lote.id,
                    Excecao.estado != "resolvida",
                )
            ):
                await _resolver_automaticamente(session, excecao, "envio_confirmado")
            await session.commit()
        return  # o mesmo recibo incerto outra vez
    if lote.estado != "aprovado":
        # Recusado, rejeitado (instruções revogadas) ou por aprovar: nunca devia ter saído.
        await inesperado(f"lote_{lote.estado}")
        return
    erro = None if resultado == "enviado" else _codigo(dados.get("erro"), f"envio_{resultado}")
    async with com_acao(session, "registar_envio"):
        if resultado == "enviado":
            if sha256 is None or not _SHA256.fullmatch(sha256):
                await registar_mensagem_recusada(
                    session, AAD_REGISTAR_ENVIO, envelope, "conteudo_invalido"
                )
                return
            ficheiro_id = await _ficheiro_de_envio(session, lote, dados, True, None)
            await _marcar_enviado(session, lote, ficheiro_id, _instante(dados.get("enviado_em")))
        elif resultado == "falhado":
            ficheiro_id = await _ficheiro_de_envio(session, lote, dados, False, erro)
            lote.estado = "rejeitado"
            lote.erro_envio = erro
            await session.flush()
            await _revogar_pendentes(session, lote.id)
        else:
            ficheiro_id = await _ficheiro_de_envio(session, lote, dados, False, erro)
            lote.estado = "envio_incerto"
            lote.erro_envio = erro
            lote.ficheiro_id = ficheiro_id
            await session.flush()
    if resultado != "enviado":
        await abrir_excecao(
            session,
            tipo="envio_falhado" if resultado == "falhado" else "envio_incerto",
            chave=f"envio:{lote.id}",
            banco_id=lote.banco_id,
            lote_id=lote.id,
            ficheiro_id=ficheiro_id,
            detalhe=erro,
        )
    await session.commit()


# --- RF-LIQ-02, 06: retorno do banco --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResultadoRetorno:
    ja_importado: bool = False
    valido: bool = True
    executados: int = 0
    recusados: int = 0
    ignorados: int = 0  # já reconciliados (TC-09)
    excecoes: int = 0
    ficheiro_id: uuid.UUID | None = None


# Ids por lista IN: o asyncpg aceita até 32.767 parâmetros por consulta, e um ficheiro de
# retorno (ou um D−5) pode ter dezenas de milhares de registos (RNF-02).
_BLOCO_IDS = 5_000


def _em_blocos[T](itens: Iterable[T]) -> Iterator[list[T]]:
    lista = sorted(itens)  # type: ignore[type-var]  # ids (UUID) e textos
    for inicio in range(0, len(lista), _BLOCO_IDS):
        yield lista[inicio : inicio + _BLOCO_IDS]


async def _creditar_contribuicoes(
    session: AsyncSession,
    instrucoes: list[Instrucao],
    ciclos: dict[uuid.UUID, Ciclo],
    kixikilas: dict[uuid.UUID, mercado.Kixikila],
    agora: datetime,
) -> None:
    """As contribuições destas instruções (já executadas, com a kixikila e o ciclo
    bloqueados) chegaram ao FLG: creditadas e lançadas (FLG / Kixikila em liquidação); as
    exceções de falta ficam resolvidas; o ciclo com todas creditadas fica reconciliado; e a
    kixikila volta a ativa sem ciclos suspensos (regra 6.5).

    Em lote, por desempenho (RNF-02, TC-22): poucas idas à BD por ficheiro em vez de uma
    dúzia por registo. Os bloqueios seguem a ordem de sempre (as contribuições depois das
    instruções, por id), cada linha fica auditada com a mesma ação e o razão continua
    idempotente pela chave de cada contribuição."""
    por_contribuicao = {i.contribuicao_id: i for i in instrucoes if i.contribuicao_id}
    contribuicoes: dict[uuid.UUID, Contribuicao] = {}
    for bloco in _em_blocos(por_contribuicao):
        contribuicoes.update(
            (c.id, c)
            for c in await session.scalars(
                select(Contribuicao)
                .where(Contribuicao.id.in_(bloco))
                .order_by(Contribuicao.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    novas = [c for _, c in sorted(contribuicoes.items()) if c.estado != "creditada"]
    if not novas:
        return
    # O ciclo da instrução (como no caminho de sempre), já bloqueado por quem chama.
    ciclo_de = {c.id: ciclos[por_contribuicao[c.id].ciclo_id] for c in novas}  # type: ignore[index]
    async with com_acao(session, "creditar_contribuicao"):
        for contribuicao in novas:
            contribuicao.estado = "creditada"
            contribuicao.creditada_em = agora
        await session.flush()
        transacoes = []
        for contribuicao in novas:
            instrucao = por_contribuicao[contribuicao.id]
            ciclo = ciclo_de[contribuicao.id]
            transacoes.append(
                lancamentos.contribuicao_creditada(
                    str(ciclo.kixikila_id),
                    str(contribuicao.participacao_id),
                    ciclo.numero,
                    instrucao.valor,
                )
            )
        await razao.registar_varias(session, transacoes)
    for bloco in _em_blocos(c.id for c in novas):
        for excecao in await session.scalars(
            select(Excecao)
            .where(
                Excecao.tipo == "contribuicao_em_falta",
                Excecao.contribuicao_id.in_(bloco),
                Excecao.estado != "resolvida",
            )
            .order_by(Excecao.id)
        ):
            await _resolver_automaticamente(session, excecao, "credito_recebido")
    tocados = {
        ciclo.id: ciclo
        for ciclo in ciclo_de.values()
        if ciclo.estado in ("em_cobranca", "suspenso")
    }
    por_creditar: set[uuid.UUID] = set()
    for bloco in _em_blocos(tocados):
        por_creditar.update(
            (
                await session.scalars(
                    select(Contribuicao.ciclo_id)
                    .where(Contribuicao.ciclo_id.in_(bloco), Contribuicao.estado != "creditada")
                    .distinct()
                )
            ).all()
        )
    completos = [c for ciclo_id, c in sorted(tocados.items()) if ciclo_id not in por_creditar]
    if not completos:
        return
    estavam_suspensas = sorted({c.kixikila_id for c in completos if c.estado == "suspenso"})
    async with com_acao(session, "reconciliar_ciclo"):
        for ciclo in completos:
            ciclo.estado = "reconciliado"
        await session.flush()
    for kixikila_id in estavam_suspensas:
        suspensos = await session.scalar(
            select(func.count()).where(Ciclo.kixikila_id == kixikila_id, Ciclo.estado == "suspenso")
        )
        if not suspensos:
            await mercado.reativar(session, kixikilas[kixikila_id])


async def _efeito_pagamento(
    session: AsyncSession, instrucao: Instrucao, ciclo: Ciclo, kixikila: mercado.Kixikila
) -> None:
    """Pagamento confirmado: sai de "A pagar ao participante" para o FLG e o ciclo fecha.
    Com o último ciclo fechado, a kixikila fica concluída e as reservas são libertadas."""
    beneficiario = (await candidaturas.participacoes_por_ids(session, {ciclo.beneficiario_id}))[
        ciclo.beneficiario_id
    ]
    async with com_acao(session, "confirmar_pagamento"):
        await razao.registar(
            session,
            lancamentos.pagamento_confirmado(
                str(kixikila.id), ciclo.numero, str(beneficiario.utilizador_id), instrucao.valor
            ),
        )
        if ciclo.estado == "pago":
            ciclo.estado = "fechado"
            await session.flush()
    # RF-NOT-01: o beneficiário recebeu a cabeça líquida (idempotente pelo ciclo).
    await _notificar(
        session,
        "pagamento_recebido",
        referencia=f"pag:{ciclo.id}",
        utilizador_id=beneficiario.utilizador_id,
        dados={
            "valor": instrucao.valor,
            "comissao": kixikila.contribuicao_mensal * kixikila.participantes - instrucao.valor,
            "data": mercado.hoje(),
            "ciclo_id": ciclo.id,
            "referencia": kixikila.referencia,
            "kixikila_id": kixikila.id,
            "participacao_id": beneficiario.id,
        },
    )
    abertos = await session.scalar(
        select(func.count()).where(Ciclo.kixikila_id == kixikila.id, Ciclo.estado != "fechado")
    )
    if not abertos and kixikila.estado == "ativa":
        await mercado.concluir(session, kixikila)
        await candidaturas.concluir_participacoes(session, kixikila.id)


async def _efeito_saida(session: AsyncSession, instrucao: Instrucao) -> None:
    """Repartição mensal confirmada: o passivo para com o banco, ou a receita da Kixi (com
    o IVA), sai do FLG (secção 10.3)."""
    if instrucao.finalidade == "comissao" and instrucao.banco_destino_id is not None:
        transacao = lancamentos.comissao_paga(
            str(instrucao.banco_destino_id), str(instrucao.id), instrucao.valor
        )
    else:
        transacao = lancamentos.receita_transferida(str(instrucao.id), instrucao.valor)
    async with com_acao(session, "confirmar_reparticao"):
        await razao.registar(session, transacao)


async def _efeito_taxa(session: AsyncSession, taxa: faturacao.TaxaAnual, agora: datetime) -> None:
    """RF-FAT-01: o débito da taxa chegou ao FLG. Lança D FLG / C Receita taxa anual / C IVA
    a pagar (uma vez por utilizador e ano, pela chave) e a taxa fica paga, o que desbloqueia
    novas candidaturas (regra 6.6)."""
    async with com_acao(session, "cobrar_taxa_anual"):
        await razao.registar(
            session,
            lancamentos.taxa_anual_cobrada(str(taxa.utilizador_id), taxa.ano, taxa.valor, taxa.iva),
        )
        await faturacao.marcar_paga(session, taxa, agora)
    # RF-NOT-01, RF-FAT-02: o comprovativo fica em `GET /me/taxas`.
    await _notificar(
        session,
        "taxa_anual_cobrada",
        referencia=f"taxa:{taxa.id}",
        utilizador_id=taxa.utilizador_id,
        dados={"valor": taxa.valor, "ano": taxa.ano, "data": mercado.hoje(), "taxa_id": taxa.id},
    )


async def _falha_taxa(session: AsyncSession, instrucao: Instrucao) -> None:
    """O banco recusou o débito da taxa: `falhou` (bloqueia novas candidaturas; nova
    tentativa no lote de cobrança seguinte) ou, na última tentativa, `em_atraso`. Não abre
    exceção contra o banco: o convénio só cobre as contribuições (a confirmar)."""
    taxa = await faturacao.taxa_da_instrucao(session, instrucao.id)
    if taxa is None:
        _log.error("taxa_anual_sem_origem", extra={"instrucao_id": str(instrucao.id)})
        return
    estado = await faturacao.registar_falha(session, taxa)
    _log.warning(
        "taxa_anual_recusada",
        extra={"taxa_id": str(taxa.id), "tentativa": taxa.tentativas, "estado": estado.value},
    )
    # RF-NOT-01, regra 6.6 (obrigatório): uma por tentativa recusada. Em `em_atraso` não se
    # avisa o Financeiro com `excecao_aberta`: não há exceção (o convénio não cobre a taxa) e
    # a cobrança manual ainda não existe.
    # TODO(RF-FAT-01): cobrança manual de uma taxa em atraso e o seu aviso ao Financeiro.
    await _notificar(
        session,
        "taxa_anual_falhou",
        referencia=f"taxa:{taxa.id}:{taxa.tentativas}",
        utilizador_id=taxa.utilizador_id,
        dados={"valor": taxa.valor, "ano": taxa.ano, "taxa_id": taxa.id},
        obrigatoria=True,
    )


async def importar_retorno(session: AsyncSession, envelope: object) -> ResultadoRetorno:
    """`kixi.liquidacao.importar_retorno` (RF-LIQ-02, RF-LIQ-06, TC-09, TC-10). Tudo numa
    transação de BD por ficheiro; faz commit.

    - Mensagem inválida (não decifra, expirou): `mensagem_recusada`, sem efeito.
    - SHA-256 já importado: nenhum efeito.
    - `valido: false`: grava o ficheiro e abre `ficheiro_rejeitado` contra o banco, sem
      reconciliar nada (o gateway já o arquivou).
    - L4: com `lote_id` no cabeçalho, o lote tem de existir, ser do banco e (com `tipo`) do
      mesmo tipo; cada registo tem de ser de uma instrução desse lote. Se não, abre
      `retorno_divergente` e não lança nada (o ficheiro inteiro, ou só o registo).
    - Cada registo procura a instrução pela referência. Executado com o valor igual
      reconcilia (contribuição creditada, taxa anual paga, pagamento confirmado ou saída do
      FLG); recusado marca a falha (numa taxa anual, `falhou` ou `em_atraso`, sem exceção).
      Uma referência desconhecida, de outro banco, revogada, ou um valor diferente abre uma
      exceção e não lança nada. Uma referência já reconciliada, mesmo
      noutro ficheiro, não tem efeito.
    """
    dados = await _abrir_mensagem(session, AAD_IMPORTAR_RETORNO, envelope, "sha256")
    if dados is None:
        return ResultadoRetorno(valido=False)
    sha256 = dados.get("sha256")
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        await registar_mensagem_recusada(
            session, AAD_IMPORTAR_RETORNO, envelope, "conteudo_invalido"
        )
        return ResultadoRetorno(valido=False)
    banco = (
        await onboarding.banco_por_codigo(session, dados["banco"])
        if isinstance(dados.get("banco"), str)
        else None
    )
    registos = dados.get("registos") if isinstance(dados.get("registos"), list) else []
    lote_cabecalho: Lote | None = None
    lote_declarado = dados.get("lote_id") not in (None, "")
    try:
        lote_id: uuid.UUID | None = uuid.UUID(str(dados.get("lote_id")))
        lote_cabecalho = await session.get(Lote, lote_id)
    except ValueError:
        lote_id = None
    if lote_cabecalho is None:
        lote_id = None
    valido = dados.get("valido") is True and banco is not None
    erro = None if valido else _codigo(dados.get("erro"), "banco_desconhecido")
    ficheiro_id = uuid7()
    async with com_acao(session, "importar_retorno"):
        inserido = await session.scalar(
            pg_insert(FicheiroBancario)
            .values(
                id=ficheiro_id,
                banco_id=banco.id if banco else None,
                lote_id=lote_id,
                direcao="retorno",
                nome=_texto(dados.get("nome"), 200),
                sha256=sha256,
                valido=valido,
                erro=erro,
                caminho_objeto=_texto(dados.get("caminho_objeto"), 500),
                registos=len(registos),
                em=_instante(dados.get("recebido_em")),
            )
            .on_conflict_do_nothing(index_elements=["sha256"])
            .returning(FicheiroBancario.id)
        )
    if inserido is None:
        await session.rollback()
        return ResultadoRetorno(ja_importado=True)
    if not valido or banco is None:
        excecao = await abrir_excecao(
            session,
            tipo="ficheiro_rejeitado",
            chave=f"ficheiro:{ficheiro_id}",
            banco_id=banco.id if banco else None,
            ficheiro_id=ficheiro_id,
            lote_id=lote_id,
            detalhe=erro,
        )
        await _avisar_ficheiro_invalido(session, ficheiro_id, erro, excecao)
        await session.commit()
        _log.error("retorno_rejeitado", extra={"ficheiro_id": str(ficheiro_id), "erro": erro})
        metricas.contar_ficheiro_rejeitado(banco.codigo if banco else None, erro)
        return ResultadoRetorno(valido=False, excecoes=1, ficheiro_id=ficheiro_id)
    tipo = dados.get("tipo")
    divergente = None
    if lote_declarado and lote_cabecalho is None:
        divergente = "lote_desconhecido"
    elif lote_cabecalho is not None and lote_cabecalho.banco_id != banco.id:
        divergente = "lote_de_outro_banco"
    elif lote_cabecalho is not None and isinstance(tipo, str) and tipo != lote_cabecalho.tipo:
        divergente = "tipo_diferente_do_lote"
    if divergente:
        await abrir_excecao(
            session,
            tipo="retorno_divergente",
            chave=f"retorno:{ficheiro_id}",
            banco_id=banco.id,
            ficheiro_id=ficheiro_id,
            lote_id=lote_id,
            detalhe=divergente,
        )
        await session.commit()
        metricas.contar_ficheiro_rejeitado(banco.codigo, divergente)
        return ResultadoRetorno(valido=False, excecoes=1, ficheiro_id=ficheiro_id)
    resultado = await _reconciliar(session, banco.id, ficheiro_id, registos, lote_id)
    await session.commit()
    return resultado


def _contribuicao_a_creditar(
    registo: dict[str, Any],
    instrucao: Instrucao,
    lote: Lote,
    banco_id: uuid.UUID,
    lote_do_cabecalho: uuid.UUID | None,
) -> bool:
    """Um débito de contribuição executado que passa todas as verificações de `_reconciliar`
    (do banco e do lote do cabeçalho, enviado, ainda não executado nem revogado, com o
    valor da instrução). Na dúvida é False e o registo segue o caminho de sempre."""
    return (
        registo["estado"] == "executado"
        and instrucao.finalidade == "contribuicao"
        and instrucao.ciclo_id is not None
        and instrucao.contribuicao_id is not None
        and instrucao.estado in ("pendente", "enviada", "recusada")
        and registo["valor"] == instrucao.valor
        and lote.banco_id == banco_id
        and lote.estado not in ("gerado", "recusado", "rejeitado")
        and (lote_do_cabecalho is None or instrucao.lote_id == lote_do_cabecalho)
    )


async def _reconciliar(
    session: AsyncSession,
    banco_id: uuid.UUID,
    ficheiro_id: uuid.UUID,
    registos: list[Any],
    lote_do_cabecalho: uuid.UUID | None = None,
) -> ResultadoRetorno:
    validos = [
        r
        for r in registos
        if isinstance(r, dict)
        and isinstance(r.get("referencia"), str)
        and type(r.get("valor")) is int
        and r.get("estado") in ("executado", "recusado")
    ]
    referencias = {r["referencia"] for r in validos}
    # Bloqueios pela ordem de sempre: as kixikilas (por id), os ciclos e só depois as
    # instruções, relidas já bloqueadas. Listas IN em blocos (RNF-02).
    ciclo_ids: set[uuid.UUID] = set()
    for bloco in _em_blocos(referencias):
        ciclo_ids.update(
            c
            for c in await session.scalars(
                select(Instrucao.ciclo_id).where(
                    Instrucao.referencia.in_(bloco), Instrucao.ciclo_id.is_not(None)
                )
            )
            if c is not None
        )
    kixikila_ids: set[uuid.UUID] = set()
    for bloco in _em_blocos(ciclo_ids):
        kixikila_ids.update(
            (await session.scalars(select(Ciclo.kixikila_id).where(Ciclo.id.in_(bloco)))).all()
        )
    kixikilas = await mercado.bloquear_varias(session, kixikila_ids)
    ciclos: dict[uuid.UUID, Ciclo] = {}
    for bloco in _em_blocos(ciclo_ids):
        ciclos.update(
            (c.id, c)
            for c in await session.scalars(
                select(Ciclo)
                .where(Ciclo.id.in_(bloco))
                .order_by(Ciclo.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    instrucoes: dict[str, Instrucao] = {}
    instrucao_ids: list[uuid.UUID] = []
    for bloco in _em_blocos(referencias):
        instrucao_ids += (
            await session.scalars(select(Instrucao.id).where(Instrucao.referencia.in_(bloco)))
        ).all()
    for bloco in _em_blocos(instrucao_ids):  # bloqueadas por id, de bloco em bloco
        instrucoes.update(
            (i.referencia, i)
            for i in await session.scalars(
                select(Instrucao)
                .where(Instrucao.id.in_(bloco))
                .order_by(Instrucao.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    lotes = {
        lote.id: lote
        for lote in await session.scalars(
            select(Lote)
            .where(Lote.id.in_({i.lote_id for i in instrucoes.values()}))
            .execution_options(populate_existing=True)
        )
    }
    executados = recusados = ignorados = excecoes = 0
    agora = _agora()
    # RNF-02 (TC-22): uma contribuição executada que passa todas as verificações espera
    # aqui e é creditada em lote (`_creditar_contribuicoes`). Qualquer outro registo
    # credita primeiro as que esperam, por isso vê sempre o estado de quem veio antes
    # (ex.: a mesma referência duas vezes no ficheiro fica `ignorados`).
    a_creditar: dict[uuid.UUID, Instrucao] = {}

    async def creditar_pendentes() -> None:
        if not a_creditar:
            return
        async with com_acao(session, "reconciliar_instrucao"):
            for pendente in a_creditar.values():
                pendente.estado = "executada"
                pendente.motivo_retorno = None
                pendente.retorno_em = agora
                pendente.ficheiro_retorno_id = ficheiro_id
            await session.flush()
        await _creditar_contribuicoes(session, list(a_creditar.values()), ciclos, kixikilas, agora)
        a_creditar.clear()

    for registo in validos:
        referencia, valor = registo["referencia"], registo["valor"]
        instrucao = instrucoes.get(referencia)
        if (
            instrucao is not None
            and instrucao.id not in a_creditar
            and _contribuicao_a_creditar(
                registo, instrucao, lotes[instrucao.lote_id], banco_id, lote_do_cabecalho
            )
        ):
            a_creditar[instrucao.id] = instrucao
            executados += 1
            continue
        await creditar_pendentes()
        if instrucao is None or lotes[instrucao.lote_id].banco_id != banco_id:
            await abrir_excecao(
                session,
                tipo="referencia_desconhecida",
                chave=f"ref:{ficheiro_id}:{referencia[:40]}",
                banco_id=banco_id,
                ficheiro_id=ficheiro_id,
                detalhe="referencia_desconhecida",
            )
            excecoes += 1
            continue
        if lote_do_cabecalho is not None and instrucao.lote_id != lote_do_cabecalho:
            # L4: o registo é de outro lote que não o do cabeçalho do ficheiro.
            await abrir_excecao(
                session,
                tipo="retorno_divergente",
                chave=f"retorno:{ficheiro_id}:{instrucao.id}",
                banco_id=banco_id,
                ficheiro_id=ficheiro_id,
                lote_id=instrucao.lote_id,
                instrucao_id=instrucao.id,
                detalhe="registo_de_outro_lote",
            )
            excecoes += 1
            continue
        if instrucao.estado == "executada":
            ignorados += 1  # já reconciliada (TC-09)
            continue
        if instrucao.estado == "revogada" or lotes[instrucao.lote_id].estado in (
            "gerado",
            "recusado",
            "rejeitado",
        ):
            await abrir_excecao(
                session,
                tipo="referencia_desconhecida",
                chave=f"ref:{ficheiro_id}:{referencia[:40]}",
                banco_id=banco_id,
                ficheiro_id=ficheiro_id,
                instrucao_id=instrucao.id,
                detalhe="instrucao_nao_enviada",
            )
            excecoes += 1
            continue
        if registo["estado"] == "executado":
            if valor != instrucao.valor or (
                instrucao.estado == "recusada" and instrucao.finalidade != "contribuicao"
            ):
                await abrir_excecao(
                    session,
                    tipo="valor_divergente",
                    chave=f"valor:{ficheiro_id}:{instrucao.id}",
                    banco_id=banco_id,
                    ficheiro_id=ficheiro_id,
                    instrucao_id=instrucao.id,
                    ciclo_id=instrucao.ciclo_id,
                    detalhe=(
                        "valor_diferente" if valor != instrucao.valor else "credito_ja_recusado"
                    ),
                )
                excecoes += 1
                continue
            taxa = None
            if instrucao.finalidade == "taxa_anual":
                taxa = await faturacao.taxa_da_instrucao(session, instrucao.id)
                if taxa is None or taxa.valor != instrucao.valor:
                    # Não devia acontecer (a taxa guarda a instrução da última tentativa):
                    # sem a taxa, não se lança nada.
                    await abrir_excecao(
                        session,
                        tipo="valor_divergente",
                        chave=f"valor:{ficheiro_id}:{instrucao.id}",
                        banco_id=banco_id,
                        ficheiro_id=ficheiro_id,
                        instrucao_id=instrucao.id,
                        detalhe="taxa_sem_origem",
                    )
                    excecoes += 1
                    continue
            async with com_acao(session, "reconciliar_instrucao"):
                instrucao.estado = "executada"
                instrucao.motivo_retorno = None
                instrucao.retorno_em = agora
                instrucao.ficheiro_retorno_id = ficheiro_id
                await session.flush()
            if taxa is not None:
                await _efeito_taxa(session, taxa, agora)
            elif instrucao.finalidade == "contribuicao" and instrucao.ciclo_id:
                await _creditar_contribuicoes(session, [instrucao], ciclos, kixikilas, agora)
            elif instrucao.finalidade == "pagamento" and instrucao.ciclo_id:
                ciclo = ciclos[instrucao.ciclo_id]
                await _efeito_pagamento(session, instrucao, ciclo, kixikilas[ciclo.kixikila_id])
            elif instrucao.finalidade in ("comissao", "receita"):
                await _efeito_saida(session, instrucao)
            executados += 1
        else:
            if instrucao.estado == "recusada":
                ignorados += 1
                continue
            async with com_acao(session, "reconciliar_instrucao"):
                instrucao.estado = "recusada"
                instrucao.motivo_retorno = _codigo(registo.get("motivo"), "recusado")
                instrucao.retorno_em = agora
                instrucao.ficheiro_retorno_id = ficheiro_id
                await session.flush()
                if instrucao.finalidade == "contribuicao":
                    await session.execute(
                        update(Contribuicao)
                        .where(
                            Contribuicao.id == instrucao.contribuicao_id,
                            Contribuicao.estado == "pendente",
                        )
                        .values(estado="falha")
                    )
            if instrucao.finalidade == "taxa_anual":
                await _falha_taxa(session, instrucao)
            if instrucao.finalidade in ("pagamento", "comissao", "receita"):
                await abrir_excecao(
                    session,
                    tipo="pagamento_falhado",
                    chave=f"pagamento:{instrucao.id}",
                    banco_id=banco_id,
                    lote_id=instrucao.lote_id,
                    ciclo_id=instrucao.ciclo_id,
                    instrucao_id=instrucao.id,
                    detalhe=instrucao.motivo_retorno,
                )
                excecoes += 1
            recusados += 1
    await creditar_pendentes()
    await _concluir_lotes(session, set(lotes))
    return ResultadoRetorno(
        executados=executados,
        recusados=recusados,
        ignorados=ignorados,
        excecoes=excecoes,
        ficheiro_id=ficheiro_id,
    )


async def _concluir_lotes(session: AsyncSession, lote_ids: set[uuid.UUID]) -> None:
    """Um lote enviado com todas as instruções respondidas fica concluído."""
    for lote_id in sorted(lote_ids):
        lote = await session.scalar(
            select(Lote)
            .where(Lote.id == lote_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if lote is None or lote.estado != "enviado":
            continue
        por_responder = await session.scalar(
            select(func.count()).where(
                Instrucao.lote_id == lote_id, Instrucao.estado.in_(("pendente", "enviada"))
            )
        )
        if not por_responder:
            async with com_acao(session, "concluir_lote"):
                lote.estado = "concluido"


# --- RF-LIQ-03, 05: D0 ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResultadoD0:
    liquidados: int = 0
    suspensos: int = 0
    pagamentos_regenerados: int = 0
    lote_pagamentos: uuid.UUID | None = None
    dia_util: bool = True


async def _liquidar(
    session: AsyncSession, ciclo: Ciclo, kixikila: mercado.Kixikila
) -> _PorInstruir | None:
    """RF-LIQ-03: lança `liquidacao_do_ciclo` (com o IVA, uma só vez pela chave `liq:`) e
    devolve a instrução de pagamento ao beneficiário, para a conta do seu mandato. Confere
    antes que as contribuições creditadas somam a cabeça e que a conta da kixikila as tem."""
    participacoes = await candidaturas.ativas_da_kixikila(session, kixikila.id)
    bancos = await onboarding.bancos_por_ids(
        session, {p.banco_id for p in participacoes} | {kixikila.banco_criador_id}
    )
    liq = calcular_liquidacao(
        kixikila.contribuicao_mensal,
        [bancos[p.banco_id].codigo for p in participacoes],
        bancos[kixikila.banco_criador_id].codigo,
        parametros_financeiros_da_versao(kixikila.parametros_versao),
    )
    creditado = await session.scalar(
        select(func.coalesce(func.sum(Contribuicao.valor), 0)).where(
            Contribuicao.ciclo_id == ciclo.id, Contribuicao.estado == "creditada"
        )
    )
    em_conta = await razao.saldo(session, lancamentos.em_liquidacao(str(kixikila.id)))
    if int(creditado or 0) != liq.cabeca or -em_conta < liq.cabeca:
        await abrir_excecao(
            session,
            tipo="balancete_desequilibrado",
            chave=f"liq:{ciclo.id}",
            ciclo_id=ciclo.id,
            detalhe="cabeca_diferente_do_creditado",
        )
        return None
    beneficiario = next(p for p in participacoes if p.id == ciclo.beneficiario_id)
    if beneficiario.conta_bancaria_id is None:
        raise ErroNegocio("sem_conta", "Beneficiário sem a conta do mandato.", 409)
    async with com_acao(session, "liquidar_ciclo"):
        await razao.registar(
            session,
            lancamentos.liquidacao_do_ciclo(
                str(kixikila.id),
                ciclo.numero,
                str(beneficiario.utilizador_id),
                liq,
                {bancos[i].codigo: str(i) for i in bancos},
            ),
        )
        ciclo.estado = "pago"
        await session.flush()
    return _PorInstruir(
        tipo="credito",
        finalidade="pagamento",
        valor=liq.liquido_beneficiario,
        destino="participante",
        conta_bancaria_id=beneficiario.conta_bancaria_id,
        ciclo_id=ciclo.id,
        chave=f"pag:{ciclo.id}",
    )


async def _valor_a_pagar(session: AsyncSession, kixikila_id: uuid.UUID, ciclo: Ciclo) -> int:
    """O líquido lançado na liquidação do ciclo (para voltar a gerar o pagamento)."""
    linhas = await razao.linhas_da_transacao(
        session, lancamentos.chave_liquidacao(str(kixikila_id), ciclo.numero)
    )
    prefixo = f"{TipoConta.A_PAGAR_PARTICIPANTE.value}:"
    return -sum(v for c, v in (linhas or {}).items() if c.startswith(prefixo))


async def _pagamento_de_novo(
    session: AsyncSession, ciclo: Ciclo, kixikila_id: uuid.UUID
) -> _PorInstruir | None:
    """Um ciclo liquidado sem instrução de pagamento ativa (lote recusado ou rejeitado)."""
    chave = f"pag:{ciclo.id}"
    if await _chaves_ativas(session, {chave}):
        return None
    beneficiario = (await candidaturas.participacoes_por_ids(session, {ciclo.beneficiario_id}))[
        ciclo.beneficiario_id
    ]
    valor = await _valor_a_pagar(session, kixikila_id, ciclo)
    if beneficiario.conta_bancaria_id is None or valor <= 0:
        raise ErroNegocio("pagamento_por_gerar", "Pagamento sem conta ou sem valor.", 409)
    return _PorInstruir(
        tipo="credito",
        finalidade="pagamento",
        valor=valor,
        destino="participante",
        conta_bancaria_id=beneficiario.conta_bancaria_id,
        ciclo_id=ciclo.id,
        chave=chave,
    )


async def _suspender(session: AsyncSession, ciclo: Ciclo, kixikila: mercado.Kixikila) -> int:
    """RF-LIQ-05, regra 6.5: uma exceção por contribuição em falta, contra o banco do
    participante; o ciclo fica suspenso e a kixikila também."""
    em_falta = list(
        (
            await session.scalars(
                select(Contribuicao).where(
                    Contribuicao.ciclo_id == ciclo.id, Contribuicao.estado != "creditada"
                )
            )
        ).all()
    )
    for contribuicao in em_falta:
        await abrir_excecao(
            session,
            tipo="contribuicao_em_falta",
            chave=f"falta:{contribuicao.id}",
            banco_id=contribuicao.banco_id,
            ciclo_id=ciclo.id,
            contribuicao_id=contribuicao.id,
            detalhe=contribuicao.estado,
        )
    async with com_acao(session, "suspender_ciclo"):
        ciclo.estado = "suspenso"
        await session.flush()
    await mercado.suspender(session, kixikila)
    await _avisar_suspensao(session, ciclo, kixikila, em_falta)
    _log.warning(
        "ciclo_suspenso",
        extra={
            "ciclo_id": str(ciclo.id),
            "kixikila_id": str(kixikila.id),
            "bancos": sorted({str(c.banco_id) for c in em_falta}),
            "em_falta": len(em_falta),
        },
    )
    return len(em_falta)


async def _avisar_suspensao(
    session: AsyncSession,
    ciclo: Ciclo,
    kixikila: mercado.Kixikila,
    em_falta: list[Contribuicao],
) -> None:
    """RF-NOT-01, regra 6.5 (obrigatórios): quem tem a contribuição em falta recebe
    `contribuicao_em_falta`; os outros participantes recebem `kixikila_suspensa`, **sem**
    dizer quem falhou. O banco e o Financeiro já foram avisados pelas exceções
    (`_avisar_excecao`). Idempotente pela contribuição e pelo ciclo."""
    kixikila_dados = {"referencia": kixikila.referencia, "kixikila_id": kixikila.id}
    faltosos = {c.participacao_id for c in em_falta}
    for contribuicao in em_falta:
        await _notificar(
            session,
            "contribuicao_em_falta",
            referencia=f"falta:{contribuicao.id}",
            utilizador_id=contribuicao.utilizador_id,
            dados={
                "valor": contribuicao.valor,
                "data": ciclo.data_liquidacao,
                "ciclo_id": ciclo.id,
                "participacao_id": contribuicao.participacao_id,
                **kixikila_dados,
            },
            obrigatoria=True,
        )
    for p in await candidaturas.ativas_da_kixikila(session, kixikila.id):
        if p.id in faltosos:
            continue
        await _notificar(
            session,
            "kixikila_suspensa",
            referencia=f"suspensa:{ciclo.id}",
            utilizador_id=p.utilizador_id,
            dados={"ciclo_id": ciclo.id, "participacao_id": p.id, **kixikila_dados},
            obrigatoria=True,
        )


async def liquidar_ciclos_d0(session: AsyncSession, hoje: date | None = None) -> ResultadoD0:
    """RF-LIQ-03, 05, job `liquidar_ciclos_d0` (só em dias úteis, regra 6.5: o pagamento
    segue no dia útil seguinte). Para os ciclos com o D0 já chegado:

    - reconciliado: lança a liquidação e gera o pagamento ao beneficiário, num lote para o
      banco de custódia, **por aprovar** (RF-LIQ-04);
    - em cobrança (contribuições por creditar): suspende o ciclo e a kixikila e abre uma
      exceção por contribuição em falta;
    - pago sem instrução de pagamento ativa: volta a gerar o pagamento.

    Uma transação (com um savepoint por kixikila); faz commit. Nada vai para a fila."""
    hoje = hoje or mercado.hoje()
    if not liquidacao.dia_util(hoje):
        return ResultadoD0(dia_util=False)
    custodia = await onboarding.banco_custodia(session)
    if custodia is None:
        _log.error("sem_banco_de_custodia")
        return ResultadoD0()
    devidos = (
        await session.execute(
            select(Ciclo.id, Ciclo.kixikila_id).where(
                Ciclo.data_liquidacao <= hoje,
                Ciclo.estado.in_(("em_cobranca", "reconciliado", "pago")),
            )
        )
    ).all()
    por_kixikila: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for ciclo_id, kixikila_id in devidos:
        por_kixikila[kixikila_id].append(ciclo_id)
    pagamentos: list[_PorInstruir] = []
    liquidados = suspensos = regenerados = 0
    for kixikila_id in sorted(por_kixikila):
        try:
            async with session.begin_nested():
                kixikila = await mercado.bloquear(session, kixikila_id)
                da_kixikila: list[_PorInstruir] = []
                n_liq = n_sus = n_reg = 0
                for ciclo in await session.scalars(
                    select(Ciclo)
                    .where(Ciclo.id.in_(por_kixikila[kixikila_id]))
                    .order_by(Ciclo.numero)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ):
                    if ciclo.estado == "reconciliado":
                        pagamento = await _liquidar(session, ciclo, kixikila)
                        if pagamento is not None:
                            da_kixikila.append(pagamento)
                            n_liq += 1
                    elif ciclo.estado == "em_cobranca":
                        await _suspender(session, ciclo, kixikila)
                        n_sus += 1
                    elif ciclo.estado == "pago":
                        pagamento = await _pagamento_de_novo(session, ciclo, kixikila_id)
                        if pagamento is not None:
                            da_kixikila.append(pagamento)
                            n_reg += 1
        except ErroNegocio as erro:
            _log.error(
                "d0_por_tratar", extra={"kixikila_id": str(kixikila_id), "erro": erro.codigo}
            )
            continue
        pagamentos += da_kixikila
        liquidados, suspensos, regenerados = (
            liquidados + n_liq,
            suspensos + n_sus,
            regenerados + n_reg,
        )
    lote = None
    if pagamentos:
        lote = await _criar_lote(
            session,
            banco_id=custodia.id,
            tipo="pagamentos",
            data_valor=hoje,
            instrucoes=pagamentos,
            gerado_por_job=JOB_D0,
        )
    await session.commit()
    return ResultadoD0(liquidados, suspensos, regenerados, lote.id if lote else None)


# --- RF-LIQ-07: repartição mensal --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResultadoReparticao:
    periodo: str | None = None
    lote_comissoes: uuid.UUID | None = None
    lote_receita: uuid.UUID | None = None


async def _em_voo(
    session: AsyncSession, finalidade: str, corte: date, banco_id: uuid.UUID | None = None
) -> int:
    """O que já foi instruído e ainda não está no saldo da conta no fim do `corte`: as
    instruções por responder e as executadas depois do corte. As recusadas e revogadas não
    contam (o valor continua por pagar)."""
    filtro = [Instrucao.finalidade == finalidade]
    if banco_id is not None:
        filtro.append(Instrucao.banco_destino_id == banco_id)
    total = await session.scalar(
        select(func.coalesce(func.sum(Instrucao.valor), 0)).where(
            *filtro,
            Instrucao.estado.in_(("pendente", "enviada"))
            | (
                (Instrucao.estado == "executada")
                & (Instrucao.retorno_em >= razao.fim_do_dia(corte))
            ),
        )
    )
    return int(total or 0)


async def reparticao_mensal(session: AsyncSession, hoje: date | None = None) -> ResultadoReparticao:
    """RF-LIQ-07, job do primeiro dia útil do mês (corre todos os dias e só age a partir do
    primeiro dia útil; a chave por mês impede repetir). Para o banco de custódia, dois lotes
    **por aprovar**:

    - comissões: uma instrução por banco com o saldo de "Comissão a pagar ao banco" no fim
      do mês anterior, menos o que já está instruído;
    - receita: K com o IVA e as taxas anuais com o IVA (receita das comissões + receita da
      taxa anual + IVA a pagar, no fim do mês anterior), menos o que já foi transferido,
      para a conta operacional da Kixi. O IVA fica no passivo e é entregue
      à AGT fora da plataforma. A confirmar: quando esse pagamento à AGT for lançado no
      razão (D IVA a pagar), esta conta tem de passar a somar só os créditos.

    M3: um destino sem conta configurada não se instrui: abre `conta_destino_em_falta` e o
    valor fica para o dia seguinte. A confirmação no retorno lança as saídas do FLG (secção
    10.3). Faz commit."""
    hoje = hoje or mercado.hoje()
    if hoje < liquidacao.primeiro_dia_util(hoje.year, hoje.month):
        return ResultadoReparticao()
    corte = hoje.replace(day=1) - timedelta(days=1)
    periodo = f"{corte:%Y-%m}"
    custodia = await onboarding.banco_custodia(session)
    if custodia is None:
        _log.error("sem_banco_de_custodia")
        return ResultadoReparticao(periodo)

    async def sem_conta(codigo: str, banco_id: uuid.UUID | None) -> None:
        await abrir_excecao(
            session,
            tipo="conta_destino_em_falta",
            chave=f"conta_destino:{codigo}",
            banco_id=banco_id,
            detalhe=f"destino={codigo}",
        )

    balancete = await razao.balancete(session, corte)
    contas_bancos = [
        c
        for c in balancete.contas
        if c.tipo == TipoConta.COMISSAO_A_PAGAR_BANCO.value and c.dono is not None
    ]
    ids = set()
    for conta in contas_bancos:
        try:
            ids.add(uuid.UUID(conta.dono or ""))
        except ValueError:
            _log.error("conta_de_comissao_sem_banco", extra={"conta": conta.codigo})
    bancos = await onboarding.bancos_por_ids(session, ids)
    comissoes = []
    for conta in contas_bancos:
        try:
            banco_id = uuid.UUID(conta.dono or "")
        except ValueError:
            continue
        chave = f"com:{periodo}:{banco_id}"
        if await _chaves_ativas(session, {chave}):
            continue
        valor = -conta.saldo - await _em_voo(session, "comissao", corte, banco_id)
        if valor <= 0:
            continue
        if banco_id not in bancos or _conta_destino(bancos[banco_id].codigo) is None:
            await sem_conta(bancos[banco_id].codigo if banco_id in bancos else "?", banco_id)
            continue
        comissoes.append(
            _PorInstruir(
                tipo="credito",
                finalidade="comissao",
                valor=valor,
                destino="banco",
                banco_destino_id=banco_id,
                chave=chave,
            )
        )
    lote_comissoes = None
    if comissoes:
        lote_comissoes = await _criar_lote(
            session,
            banco_id=custodia.id,
            tipo="comissoes",
            data_valor=hoje,
            instrucoes=comissoes,
            gerado_por_job=JOB_REPARTICAO,
        )

    lote_receita = None
    chave = f"rec:{periodo}"
    if not await _chaves_ativas(session, {chave}):
        # A receita das comissões, a da taxa anual (RF-FAT-01) e o IVA de ambas.
        saldos = await razao.saldos(
            session, [lancamentos.RECEITA, lancamentos.RECEITA_TAXA, lancamentos.IVA], corte
        )
        transferido = await session.scalar(
            select(func.coalesce(func.sum(Instrucao.valor), 0)).where(
                Instrucao.finalidade == "receita",
                Instrucao.estado.in_(("pendente", "enviada", "executada")),
            )
        )
        valor = -sum(saldos.values()) - int(transferido or 0)
        if valor > 0 and _conta_destino(CONTA_KIXI) is None:
            await sem_conta(CONTA_KIXI, None)
        elif valor > 0:
            lote_receita = await _criar_lote(
                session,
                banco_id=custodia.id,
                tipo="receita",
                data_valor=hoje,
                instrucoes=[
                    _PorInstruir(
                        tipo="credito",
                        finalidade="receita",
                        valor=valor,
                        destino="kixi",
                        chave=chave,
                    )
                ],
                gerado_por_job=JOB_REPARTICAO,
            )
    await session.commit()
    return ResultadoReparticao(
        periodo,
        lote_comissoes.id if lote_comissoes else None,
        lote_receita.id if lote_receita else None,
    )


# --- RF-LIQ-04, TC-12: aprovação dos lotes -----------------------------------------------------


async def aprovacao_repetida(
    session: AsyncSession, lote_id: uuid.UUID, operador_id: uuid.UUID, chave_idempotencia: str
) -> Lote | None:
    """RNF-11: o mesmo pedido de aprovação (mesma Idempotency-Key) devolve o lote, sem
    voltar a pedir o código TOTP."""
    lote = await session.get(Lote, lote_id)
    if lote is not None and lote.aprovacao_chave == _chave_operador(
        operador_id, chave_idempotencia
    ):
        return lote
    return None


async def aprovar_lote(
    session: AsyncSession,
    fila: Fila,
    lote_id: uuid.UUID,
    operador_id: uuid.UUID,
    chave_idempotencia: str,
) -> Lote:
    """RF-LIQ-04: um Financeiro aprova (o TOTP novo é verificado antes, na API). Quem gerou
    o lote não o aprova (quatro olhos, também por CHECK); um lote gerado por um job basta
    um Financeiro. Pagamentos, comissões e receita exigem um extrato do FLG que confira
    (A2). Também se aprovam os lotes de cobrança retidos (M2). Só depois do commit vai para
    a fila. Faz commit."""
    chave = _chave_operador(operador_id, chave_idempotencia)
    lote = await session.scalar(
        select(Lote)
        .where(Lote.id == lote_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if lote is None:
        raise _nao_encontrado("Lote")
    if lote.aprovacao_chave == chave:
        return lote
    if lote.estado != "gerado":
        raise ErroNegocio("estado_invalido", "O lote já não está por aprovar.", 409)
    if lote.gerado_por_operador_id == operador_id:
        raise ErroNegocio(
            "quatro_olhos", "O lote tem de ser aprovado por outra pessoa (quatro olhos).", 403
        )
    if lote.tipo in TIPOS_COM_APROVACAO:
        await _exigir_extrato(session, lote)
    async with com_acao(session, "aprovar_lote"):
        lote.estado = "aprovado"
        lote.aprovado_por = operador_id
        lote.aprovado_em = _agora()
        lote.aprovacao_chave = chave
    await session.commit()
    await enviar(session, fila, [lote.id])
    return lote


async def recusar_lote(
    session: AsyncSession,
    lote_id: uuid.UUID,
    operador_id: uuid.UUID,
    motivo: str,
    chave_idempotencia: str = "",
) -> Lote:
    """O Financeiro recusa, com motivo: as instruções são revogadas e o job seguinte gera um
    lote novo, com referências novas (pagamentos em D0, repartição no dia seguinte,
    cobranças por aprovar). A mesma Idempotency-Key devolve o lote; outra chave num lote já
    recusado dá 409 (L3). Faz commit."""
    motivo = motivo.strip()
    if len(motivo) < 3:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo da recusa.")
    chave = _chave_operador(operador_id, chave_idempotencia)
    lote = await session.scalar(
        select(Lote)
        .where(Lote.id == lote_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if lote is None:
        raise _nao_encontrado("Lote")
    if lote.estado == "recusado":
        if lote.recusa_chave == chave:
            return lote
        raise ErroNegocio("ja_recusado", "O lote já foi recusado.", 409)
    if lote.estado != "gerado":
        raise ErroNegocio("estado_invalido", "O lote já não está por aprovar.", 409)
    async with com_acao(session, "recusar_lote"):
        lote.estado = "recusado"
        lote.recusado_por = operador_id
        lote.recusado_em = _agora()
        lote.motivo_recusa = motivo[:500]
        lote.recusa_chave = chave
        await session.flush()
        await _revogar_pendentes(session, lote.id)
    await session.commit()
    return lote


# --- Exceções: escalar, resolver, incumprimento (O07, regra 6.5) ------------------------------


def _nota(nota: str) -> str:
    nota = nota.strip()
    maximo = parametros_liquidacao().nota_max
    if len(nota) < 3:
        raise ErroNegocio("nota_obrigatoria", "Escreva uma nota.")
    if len(nota) > maximo:
        raise ErroNegocio("nota_longa", f"A nota tem no máximo {maximo} caracteres.")
    return nota


async def _excecao_bloqueada(session: AsyncSession, excecao_id: uuid.UUID) -> Excecao:
    excecao = await session.scalar(
        select(Excecao)
        .where(Excecao.id == excecao_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if excecao is None:
        raise _nao_encontrado("Exceção")
    return excecao


async def escalar_excecao(
    session: AsyncSession,
    excecao_id: uuid.UUID,
    operador_id: uuid.UUID,
    nota: str,
    chave_idempotencia: str | None = None,
) -> Excecao:
    """Escala, com nota. Com Idempotency-Key, a mesma chave devolve a exceção e outra chave
    numa exceção que já não está aberta dá 409 (L3). Faz commit."""
    nota = _nota(nota)
    chave = _chave_operador(operador_id, chave_idempotencia) if chave_idempotencia else None
    excecao = await _excecao_bloqueada(session, excecao_id)
    if chave is not None and excecao.escalada_chave == chave:
        return excecao
    if excecao.estado != "aberta":
        raise ErroNegocio("estado_invalido", "Só se escala uma exceção aberta.", 409)
    async with com_acao(session, "escalar_excecao"):
        excecao.estado = "escalada"
        excecao.escalada_em = _agora()
        excecao.escalada_por = operador_id
        excecao.escalada_chave = chave
        await session.flush()
        await _evento(session, excecao.id, "escalada", nota)
    await session.commit()
    return excecao


async def resolver_excecao(
    session: AsyncSession,
    excecao_id: uuid.UUID,
    operador_id: uuid.UUID,
    nota: str,
    chave_idempotencia: str = "",
    decisao: str | None = None,
) -> Excecao:
    """Resolução manual, com nota (O07, "Registar crédito"). **Não lança dinheiro**: uma
    contribuição em falta só fica creditada com o retorno do banco (o ciclo continua
    suspenso até lá).

    - `envio_incerto` exige `decisao` (A1): `nao_chegou` rejeita o lote e revoga as
      instruções (o job seguinte gera outro, com referências novas); `chegou` passa-o a
      `enviado`.
    - `pagamento_falhado` num pagamento: revoga a instrução e gera um lote novo, gerado por
      quem resolve e por aprovar por outra pessoa (TC-12). Numa comissão ou receita, revoga
      a instrução: a repartição seguinte inclui o valor.
    - `incumprimento_reportado` desbloqueia o cliente: quatro olhos, quem resolve não pode
      ser quem reportou nem quem escalou (L3; também por CHECK).

    A mesma Idempotency-Key devolve a exceção; outra chave numa exceção já resolvida dá 409.
    Faz commit."""
    nota = _nota(nota)
    chave = _chave_operador(operador_id, chave_idempotencia)
    alvo = await session.get(Excecao, excecao_id)
    if alvo is None:
        raise _nao_encontrado("Exceção")
    if alvo.estado == "resolvida":
        if alvo.resolucao_chave == chave:
            return alvo
        raise ErroNegocio("ja_resolvida", "A exceção já está resolvida.", 409)
    if alvo.tipo == "envio_incerto" and decisao not in ("nao_chegou", "chegou"):
        raise ErroNegocio(
            "decisao_obrigatoria", "Diga se o ficheiro chegou ou não chegou ao banco.", 422
        )
    # Bloqueios pela ordem de sempre: a kixikila do pagamento (ou o lote) antes da exceção.
    instrucao = await session.get(Instrucao, alvo.instrucao_id) if alvo.instrucao_id else None
    if instrucao is not None and instrucao.ciclo_id is not None:
        kixikila_id = await session.scalar(
            select(Ciclo.kixikila_id).where(Ciclo.id == instrucao.ciclo_id)
        )
        if kixikila_id is not None:
            await mercado.bloquear(session, kixikila_id)
    lote = None
    if alvo.tipo == "envio_incerto" and alvo.lote_id is not None:
        lote = await session.scalar(
            select(Lote)
            .where(Lote.id == alvo.lote_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    excecao = await _excecao_bloqueada(session, excecao_id)
    if excecao.estado == "resolvida":
        raise ErroNegocio("ja_resolvida", "A exceção já está resolvida.", 409)
    if excecao.tipo == "incumprimento_reportado" and operador_id in (
        excecao.aberta_por,
        excecao.escalada_por,
    ):
        raise ErroNegocio(
            "quatro_olhos",
            "O desbloqueio tem de ser feito por outra pessoa (quatro olhos).",
            403,
        )
    if excecao.tipo == "pagamento_falhado" and instrucao is not None:
        await _repor_pagamento(session, instrucao.id, operador_id)
    if lote is not None and lote.estado == "envio_incerto":
        async with com_acao(session, "decidir_envio_incerto"):
            if decisao == "chegou":
                if lote.ficheiro_id is None:  # pragma: no cover - o incerto grava o recibo
                    raise ErroNegocio("sem_recibo", "O lote não tem o recibo do envio.", 409)
                await _marcar_enviado(session, lote, lote.ficheiro_id, None)
            else:
                lote.estado = "rejeitado"
                lote.erro_envio = "nao_chegou"
                await session.flush()
                await _revogar_pendentes(session, lote.id)
    async with com_acao(session, "resolver_excecao"):
        excecao.estado = "resolvida"
        excecao.resolvida_em = _agora()
        excecao.resolvida_por = operador_id
        excecao.nota_resolucao = nota if not decisao else f"[{decisao}] {nota}"[:500]
        excecao.resolucao_chave = chave
        await session.flush()
        await _evento(session, excecao.id, "resolvida", excecao.nota_resolucao)
    await session.commit()
    return excecao


async def _repor_pagamento(
    session: AsyncSession, instrucao_id: uuid.UUID, operador_id: uuid.UUID
) -> None:
    """A kixikila (se a houver) já vem bloqueada."""
    instrucao = await session.scalar(
        select(Instrucao)
        .where(Instrucao.id == instrucao_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if instrucao is None or instrucao.estado != "recusada":
        return
    ciclo = None
    if instrucao.finalidade == "pagamento" and instrucao.ciclo_id is not None:
        ciclo = await session.scalar(
            select(Ciclo)
            .where(Ciclo.id == instrucao.ciclo_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    async with com_acao(session, "revogar_instrucao"):
        instrucao.estado = "revogada"
        await session.flush()
    if ciclo is None or ciclo.estado != "pago":
        return
    pagamento = await _pagamento_de_novo(session, ciclo, ciclo.kixikila_id)
    if pagamento is None:
        return
    lote = await session.get(Lote, instrucao.lote_id)
    if lote is None:  # pragma: no cover - a FK garante-o
        return
    await _criar_lote(
        session,
        banco_id=lote.banco_id,
        tipo="pagamentos",
        data_valor=mercado.hoje(),
        instrucoes=[pagamento],
        gerado_por_operador_id=operador_id,
    )


async def reportar_incumprimento(
    session: AsyncSession,
    banco_id: uuid.UUID,
    contribuicao_id: uuid.UUID,
    operador_id: uuid.UUID | None = None,
) -> Excecao:
    """Regra 6.5: o supervisor do banco reporta que o cliente não pagou a contribuição. Abre
    `incumprimento_reportado`, que bloqueia novas candidaturas do participante até ser
    resolvida (por outra pessoa). Só para os clientes do próprio banco (TC-17: de outro
    banco, 404). Repetir devolve a mesma exceção. Faz commit. A confirmar com o banco
    piloto: quem reporta e quando.

    **Aceita contribuições já creditadas, de propósito:** pelo convénio (regra 6.5, questão
    1), o banco credita o FLG até D0 quer o cliente lhe pague quer não, e recupera o valor
    fora da plataforma. Uma contribuição creditada cujo cliente não pagou ao banco é
    exatamente o caso a reportar; recusá-la tornaria o bloqueio impossível."""
    contribuicao = await session.scalar(
        select(Contribuicao).where(
            Contribuicao.id == contribuicao_id, Contribuicao.banco_id == banco_id
        )
    )
    if contribuicao is None:
        raise _nao_encontrado("Contribuição")
    excecao = await abrir_excecao(
        session,
        tipo="incumprimento_reportado",
        chave=f"incumprimento:{contribuicao.id}",
        banco_id=banco_id,
        ciclo_id=contribuicao.ciclo_id,
        contribuicao_id=contribuicao.id,
        utilizador_id=contribuicao.utilizador_id,
        detalhe="reportado_pelo_banco",
        aberta_por=operador_id,
    )
    await session.commit()
    return excecao


# --- RF-RAZ-05: balancete ----------------------------------------------------------------------


async def verificar_balancete(session: AsyncSession) -> razao.Verificacao:
    """Job de 2 em 2 minutos (`KIXI_BALANCETE_INTERVALO_MINUTOS`) e diário (RF-RAZ-05): se
    o razão não fechar, abre `balancete_desequilibrado` e regista um erro no log (TC-14).
    Confere também o FLG com o último extrato do banco de custódia (A2). Guarda o resultado
    em `verificacao_razao`, que o painel O01 lê sem recalcular (L6). Atualiza as métricas
    do RNF-14 (`_atualizar_metricas`). **Sem commit** (o job confirma)."""
    verificacao = await razao.verificar_equilibrio(session)
    if not verificacao.equilibrado:
        _log.error(
            "balancete_desequilibrado",
            extra={
                "total": verificacao.total,
                "transacoes": len(verificacao.transacoes_desequilibradas),
            },
        )
        await abrir_excecao(
            session,
            tipo="balancete_desequilibrado",
            chave="balancete",
            detalhe=f"total={verificacao.total}",
        )
    if verificacao.contas_com_natureza_errada:
        _log.warning(
            "contas_com_saldo_do_lado_errado",
            extra={"contas": len(verificacao.contas_com_natureza_errada)},
        )
    conferencia = await conferir_flg(session)
    if conferencia is not None and not conferencia.confere:
        _log.error("flg_nao_confere", extra={"data": str(conferencia.extrato.data)})
    await _atualizar_metricas(session, verificacao, conferencia)
    session.add(
        VerificacaoRazao(
            equilibrado=verificacao.equilibrado,
            total=verificacao.total,
            transacoes_desequilibradas=len(verificacao.transacoes_desequilibradas),
            contas_com_natureza_errada=len(verificacao.contas_com_natureza_errada),
            flg_confere=conferencia.confere if conferencia else None,
        )
    )
    await session.flush()
    return verificacao


async def _atualizar_metricas(
    session: AsyncSession, verificacao: razao.Verificacao, conferencia: "ConferenciaFlg | None"
) -> None:
    """RNF-14: os gauges do balancete, do FLG e das exceções abertas (só contagens e
    cêntimos; nenhum id)."""
    metricas.RAZAO_DESEQUILIBRIO.set(verificacao.desequilibrio)
    metricas.RAZAO_TRANSACOES_DESEQUILIBRADAS.set(len(verificacao.transacoes_desequilibradas))
    metricas.RAZAO_ULTIMA_VERIFICACAO.set(_agora().timestamp())
    if conferencia is not None and conferencia.extrato.banco_id is not None:
        bancos = await onboarding.bancos_por_ids(session, {conferencia.extrato.banco_id})
        banco = bancos.get(conferencia.extrato.banco_id)
        metricas.FLG_DIFERENCA.labels(metricas.etiqueta_banco(banco.codigo if banco else None)).set(
            (conferencia.extrato.saldo_final or 0) - conferencia.saldo_razao
        )
    abertas = dict(
        (
            await session.execute(
                select(Excecao.tipo, func.count())
                .where(Excecao.estado != "resolvida")
                .group_by(Excecao.tipo)
            )
        ).all()
    )
    for tipo in TIPOS_EXCECAO:
        metricas.EXCECOES_ABERTAS.labels(tipo).set(int(abertas.get(tipo, 0)))


async def registar_mensagem_recusada(
    session: AsyncSession, tarefa: str, envelope: object, motivo: str
) -> Excecao:
    """Contrato v1.1: uma mensagem que não decifra, expirou ou tem o id errado abre
    `mensagem_recusada`, só com a tarefa, o id, o kid e o motivo (nunca o conteúdo). Não se
    repete (repetir não a tornaria válida); os retornos perdidos reprocessam-se a partir do
    arquivo do gateway. Faz commit."""
    await session.rollback()
    ident = _ID_SEGURO.sub("", env.id_do_envelope(envelope) or "")[:80] or "-"
    kid = _ID_SEGURO.sub("", env.kid_do_envelope(envelope) or "")[:16] or "-"
    motivo = _codigo(motivo, "invalida")
    excecao = await abrir_excecao(
        session,
        tipo="mensagem_recusada",
        chave=f"msg:{tarefa}:{ident}:{motivo}",
        detalhe=f"tarefa={tarefa};id={ident};kid={kid};motivo={motivo}",
    )
    await session.commit()
    _log.error("mensagem_recusada", extra={"tarefa": tarefa, "id": ident, "motivo": motivo})
    if tarefa in (AAD_IMPORTAR_RETORNO, AAD_IMPORTAR_EXTRATO):
        # Um retorno ou extrato que nem se abre também é um ficheiro que não entrou.
        metricas.contar_ficheiro_rejeitado(None, "mensagem_recusada")
    return excecao


async def _abrir_mensagem(
    session: AsyncSession, tarefa: str, envelope: object, campo_id: str
) -> dict[str, Any] | None:
    try:
        return env.abrir(tarefa, envelope, campo_id)
    except env.EnvelopeInvalido as erro:
        await registar_mensagem_recusada(session, tarefa, envelope, str(erro))
        return None


async def contas_destino_em_falta(session: AsyncSession) -> list[str]:
    """M3: os códigos dos bancos ativos e `KIXI` sem conta de destino configurada. Verificado
    no arranque da API fora de dev e antes de gerar a repartição."""
    codigos = [b.codigo for b in await onboarding.listar_bancos_ativos(session)]
    return [c for c in [CONTA_KIXI, *codigos] if _conta_destino(c) is None]


async def _problemas_cobranca(
    session: AsyncSession, banco_id: uuid.UUID, instrucoes: list[_PorInstruir], hoje: date
) -> list[str]:
    """M2: invariantes de um lote de cobrança antes de sair sem aprovação. Qualquer falha
    deixa o lote por aprovar, com a exceção `cobranca_fora_do_padrao`. Os débitos da taxa
    anual têm os seus (`_problemas_taxas`); os limites contam o lote inteiro."""
    p = parametros_liquidacao()
    problemas: set[str] = set()
    total = sum(i.valor for i in instrucoes)
    taxas = [i for i in instrucoes if i.finalidade == "taxa_anual"]
    instrucoes = [i for i in instrucoes if i.finalidade != "taxa_anual"]
    if any(i.recobranca for i in instrucoes):
        problemas.add("recobranca")
    if total > p.cobranca_max_por_lote:
        problemas.add("acima_do_limite_do_lote")
    hoje_total = await session.scalar(
        select(func.coalesce(func.sum(Lote.total), 0)).where(
            Lote.banco_id == banco_id,
            Lote.tipo == "contribuicoes",
            Lote.data_valor == hoje,
            Lote.estado.not_in(("recusado", "rejeitado")),
        )
    )
    if int(hoje_total or 0) + total > p.cobranca_max_diaria_por_banco:
        problemas.add("acima_do_limite_diario")
    ciclos = {
        c.id: c
        for bloco in _em_blocos({i.ciclo_id for i in instrucoes if i.ciclo_id})
        for c in await session.scalars(select(Ciclo).where(Ciclo.id.in_(bloco)))
    }
    kixikilas = await mercado.por_ids(session, {c.kixikila_id for c in ciclos.values()})
    participacoes = await candidaturas.participacoes_por_ids(
        session, {i.participacao_id for i in instrucoes if i.participacao_id}
    )
    contribuicoes = {
        c.id: c
        for bloco in _em_blocos({i.contribuicao_id for i in instrucoes if i.contribuicao_id})
        for c in await session.scalars(select(Contribuicao).where(Contribuicao.id.in_(bloco)))
    }
    ja_ativas = await _chaves_ativas(session, {i.chave for i in instrucoes})
    vistos: set[tuple[uuid.UUID | None, uuid.UUID | None]] = set()
    for i in instrucoes:
        ciclo = ciclos.get(i.ciclo_id) if i.ciclo_id else None
        participacao = participacoes.get(i.participacao_id) if i.participacao_id else None
        contribuicao = contribuicoes.get(i.contribuicao_id) if i.contribuicao_id else None
        if ciclo is None or contribuicao is None or participacao is None:
            problemas.add("instrucao_sem_origem")
            continue
        if i.valor != kixikilas[ciclo.kixikila_id].contribuicao_mensal or i.valor != (
            contribuicao.valor
        ):
            problemas.add("valor_diferente_da_contribuicao")
        if participacao.estado != "ativa" or participacao.mandato_aceite_em is None:
            problemas.add("participacao_sem_mandato")
        if participacao.conta_bancaria_id != i.conta_bancaria_id:
            problemas.add("conta_diferente_do_mandato")
        if (
            contribuicao.participacao_id != participacao.id
            or contribuicao.ciclo_id != ciclo.id
            or contribuicao.banco_id != banco_id
        ):
            problemas.add("contribuicao_incoerente")
        chave = (participacao.id, ciclo.id)
        if chave in vistos or i.chave in ja_ativas:
            problemas.add("debito_duplicado")
        vistos.add(chave)
    problemas |= await _problemas_taxas(session, banco_id, taxas)
    return sorted(problemas)


async def _problemas_taxas(
    session: AsyncSession, banco_id: uuid.UUID, instrucoes: list[_PorInstruir]
) -> set[str]:
    """Invariantes de cada débito da taxa anual (RF-FAT-01): o valor é o do parâmetro em
    vigor e o da taxa; a taxa está por pagar (`pendente` ou `falhou`) e a tentativa é a
    devida; uma por utilizador, ano e tentativa; a conta é a do mandato de uma participação
    ativa do próprio, neste banco, com um texto que autoriza a taxa e **este valor** (M2,
    revisão S5: senão `valor_nao_autorizado_pelo_mandato`)."""
    if not instrucoes:
        return set()
    problemas: set[str] = set()
    politica = parametros_taxa_anual()
    valor_em_vigor = parametros_financeiros().taxa_anual
    taxas = await faturacao.taxas_por_ids(session, {i.taxa_id for i in instrucoes if i.taxa_id})
    participacoes = await candidaturas.participacoes_por_ids(
        session, {i.participacao_id for i in instrucoes if i.participacao_id}
    )
    ja_ativas = await _chaves_ativas(session, {i.chave for i in instrucoes})
    vistas: set[tuple[uuid.UUID, int]] = set()
    for i in instrucoes:
        taxa = taxas.get(i.taxa_id) if i.taxa_id else None
        participacao = participacoes.get(i.participacao_id) if i.participacao_id else None
        if taxa is None or participacao is None:
            problemas.add("taxa_sem_origem")
            continue
        if i.valor != valor_em_vigor or i.valor != taxa.valor:
            problemas.add("valor_diferente_da_taxa")
        if (
            taxa.estado not in ("pendente", "falhou")
            or taxa.falhas >= politica.max_tentativas
            or i.tentativa != faturacao.tentativa_a_instruir(taxa.tentativas, taxa.falhas)
            or i.tentativa > politica.max_tentativas
            or i.chave != faturacao.chave_instrucao(str(taxa.utilizador_id), taxa.ano, i.tentativa)
        ):
            problemas.add("taxa_nao_pendente")
        if (
            participacao.utilizador_id != taxa.utilizador_id
            or participacao.banco_id != banco_id
            or participacao.estado != "ativa"
            or participacao.mandato_aceite_em is None
            or participacao.mandato_versao not in politica.versoes_mandato_com_taxa
        ):
            problemas.add("taxa_sem_mandato")
        elif not politica.autoriza(participacao.mandato_versao, i.valor):
            problemas.add("valor_nao_autorizado_pelo_mandato")
        if participacao.conta_bancaria_id != i.conta_bancaria_id:
            problemas.add("conta_diferente_do_mandato")
        if (taxa.utilizador_id, taxa.ano) in vistas or i.chave in ja_ativas:
            problemas.add("taxa_duplicada")
        vistas.add((taxa.utilizador_id, taxa.ano))
    return problemas


async def _ficheiro_de_envio(
    session: AsyncSession, lote: Lote, dados: dict[str, Any], valido: bool, erro: str | None
) -> uuid.UUID:
    """Grava o recibo do envio (idempotente pelo SHA-256 quando o ficheiro existe)."""
    sha256 = dados.get("sha256")
    sha256 = sha256 if isinstance(sha256, str) and _SHA256.fullmatch(sha256) else None
    valores = {
        "banco_id": lote.banco_id,
        "lote_id": lote.id,
        "direcao": "envio",
        "nome": _texto(dados.get("nome"), 200),
        "sha256": sha256,
        "valido": valido,
        "erro": erro,
        "caminho_objeto": _texto(dados.get("caminho_objeto"), 500),
        "registos": lote.registos,
        "em": _instante(dados.get("enviado_em")),
    }
    if sha256 is None:
        ficheiro = FicheiroBancario(**valores)
        session.add(ficheiro)
        await session.flush()
        return ficheiro.id
    await session.execute(
        pg_insert(FicheiroBancario)
        .values(id=uuid7(), **valores)
        .on_conflict_do_nothing(index_elements=["sha256"])
    )
    ficheiro_id = await session.scalar(
        select(FicheiroBancario.id).where(FicheiroBancario.sha256 == sha256)
    )
    if ficheiro_id is None:  # pragma: no cover - só se a BD falhar
        raise RuntimeError("ficheiro de envio por gravar")
    return ficheiro_id


def _resultado_do_envio(dados: dict[str, Any]) -> str:
    """Contrato v1.1: `enviado`, `falhado` ou `incerto`. Uma mensagem sem `resultado` com
    `ok: false` conta como incerta (não se sabe se o banco tem o ficheiro): nunca se gera
    outro lote por causa dela sem uma pessoa decidir (A1)."""
    resultado = dados.get("resultado")
    if resultado in ("enviado", "falhado", "incerto"):
        if resultado == "enviado" and dados.get("ok") is not True:
            return "incerto"
        return str(resultado)
    return "enviado" if dados.get("ok") is True else "incerto"


async def _marcar_enviado(
    session: AsyncSession, lote: Lote, ficheiro_id: uuid.UUID, enviado_em: datetime | None
) -> None:
    lote.estado = "enviado"
    lote.enviado_em = enviado_em or _agora()
    if lote.ficheiro_id is None:
        lote.ficheiro_id = ficheiro_id
    await session.flush()
    await session.execute(
        update(Instrucao)
        .where(Instrucao.lote_id == lote.id, Instrucao.estado == "pendente")
        .values(estado="enviada")
    )


@dataclass(frozen=True, slots=True)
class ResultadoExtrato:
    ja_importado: bool = False
    valido: bool = True
    confere: bool | None = None
    saldo_razao: int | None = None


async def importar_extrato(session: AsyncSession, envelope: object) -> ResultadoExtrato:
    """`kixi.liquidacao.importar_extrato` (contrato v1.1, A2): o extrato da conta FLG enviado
    pelo banco de custódia. Idempotente pelo SHA-256; só de acrescento. Um extrato inválido,
    de outro banco, ou cujo saldo inicial mais os movimentos não dá o saldo final, fica
    gravado como inválido e abre `ficheiro_rejeitado`. Faz commit."""
    dados = await _abrir_mensagem(session, AAD_IMPORTAR_EXTRATO, envelope, "sha256")
    if dados is None:
        return ResultadoExtrato(valido=False)
    sha256 = dados.get("sha256")
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        await registar_mensagem_recusada(
            session, AAD_IMPORTAR_EXTRATO, envelope, "conteudo_invalido"
        )
        return ResultadoExtrato(valido=False)
    banco = (
        await onboarding.banco_por_codigo(session, dados["banco"])
        if isinstance(dados.get("banco"), str)
        else None
    )
    custodia = await onboarding.banco_custodia(session)
    movimentos = dados.get("movimentos") if isinstance(dados.get("movimentos"), list) else []
    saldo_inicial, saldo_final = dados.get("saldo_inicial"), dados.get("saldo_final")
    try:
        dia: date | None = date.fromisoformat(str(dados.get("data")))
    except ValueError:
        dia = None
    erro = None
    if dados.get("valido") is not True:
        erro = _codigo(dados.get("erro"), "extrato_invalido")
    elif banco is None or custodia is None or banco.id != custodia.id:
        erro = "banco_nao_e_de_custodia"
    elif dia is None or type(saldo_inicial) is not int or type(saldo_final) is not int:
        erro = "extrato_incompleto"
    elif not all(isinstance(m, dict) and type(m.get("valor")) is int for m in movimentos) or (
        saldo_inicial + sum(m["valor"] for m in movimentos) != saldo_final
    ):
        erro = "extrato_incoerente"
    valido = erro is None
    saldo_razao = await razao.saldo(session, lancamentos.FLG, dia) if valido and dia else None
    extrato_id = uuid7()
    async with com_acao(session, "importar_extrato"):
        inserido = await session.scalar(
            pg_insert(ExtratoFlg)
            .values(
                id=extrato_id,
                banco_id=banco.id if banco else None,
                sha256=sha256,
                nome=_texto(dados.get("nome"), 200),
                caminho_objeto=_texto(dados.get("caminho_objeto"), 500),
                valido=valido,
                erro=erro,
                data=dia if valido else None,
                saldo_inicial=saldo_inicial if valido else None,
                saldo_final=saldo_final if valido else None,
                movimentos=len(movimentos),
                recebido_em=_instante(dados.get("recebido_em")),
                saldo_razao_na_importacao=saldo_razao,
            )
            .on_conflict_do_nothing(index_elements=["sha256"])
            .returning(ExtratoFlg.id)
        )
    if inserido is None:
        await session.rollback()
        return ResultadoExtrato(ja_importado=True)
    if not valido:
        excecao = await abrir_excecao(
            session,
            tipo="ficheiro_rejeitado",
            chave=f"extrato:{extrato_id}",
            banco_id=banco.id if banco else None,
            detalhe=f"extrato:{erro}",
        )
        await _avisar_ficheiro_invalido(session, extrato_id, f"extrato_{erro}", excecao)
        await session.commit()
        metricas.contar_ficheiro_rejeitado(banco.codigo if banco else None, f"extrato_{erro}")
        return ResultadoExtrato(valido=False)
    await session.commit()
    confere = saldo_razao == saldo_final
    if banco is not None and saldo_razao is not None and type(saldo_final) is int:
        metricas.FLG_DIFERENCA.labels(metricas.etiqueta_banco(banco.codigo)).set(
            saldo_final - saldo_razao
        )
    if not confere:
        _log.error("flg_nao_confere", extra={"extrato_id": str(extrato_id), "data": str(dia)})
    return ResultadoExtrato(confere=confere, saldo_razao=saldo_razao)


@dataclass(frozen=True, slots=True)
class ConferenciaFlg:
    extrato: ExtratoFlg
    saldo_razao: int

    @property
    def confere(self) -> bool:
        return self.extrato.saldo_final == self.saldo_razao


async def conferir_flg(
    session: AsyncSession, *, desde: date | None = None, ate: date | None = None
) -> ConferenciaFlg | None:
    """O extrato válido mais recente do banco de custódia (com data ≥ `desde` ou ≤ `ate`)
    e o saldo do FLG no razão nessa data, calculado agora."""
    custodia = await onboarding.banco_custodia(session)
    if custodia is None:
        return None
    consulta = select(ExtratoFlg).where(
        ExtratoFlg.valido.is_(True), ExtratoFlg.banco_id == custodia.id
    )
    if desde is not None:
        consulta = consulta.where(ExtratoFlg.data >= desde)
    if ate is not None:
        consulta = consulta.where(ExtratoFlg.data <= ate)
    extrato = await session.scalar(
        consulta.order_by(ExtratoFlg.data.desc(), ExtratoFlg.criado_em.desc()).limit(1)
    )
    if extrato is None or extrato.data is None:
        return None
    return ConferenciaFlg(extrato, await razao.saldo(session, lancamentos.FLG, extrato.data))


def _chave_operador(operador_id: uuid.UUID, chave_idempotencia: str) -> str:
    return hashlib.sha256(f"{operador_id}:{chave_idempotencia}".encode()).hexdigest()


async def _exigir_extrato(session: AsyncSession, lote: Lote) -> None:
    """A2: um lote que tira dinheiro do FLG só se aprova com um extrato do banco de custódia
    com data ≥ à data-valor do lote e cujo saldo confira com o razão nessa data. Assim um
    retorno `executado` falso de um banco (que credita o FLG só no razão) não chega para
    pagar. A confirmar: a idade máxima do extrato e se há extratos intradiários."""
    conferencia = await conferir_flg(session, desde=lote.data_valor)
    if conferencia is None:
        raise ErroNegocio(
            "extrato_em_falta",
            "Falta o extrato da conta FLG do banco de custódia com data igual ou posterior à "
            "do lote.",
            409,
        )
    if not conferencia.confere:
        raise ErroNegocio(
            "flg_nao_confere",
            "O saldo do extrato da conta FLG não confere com o razão: não se aprovam saídas.",
            409,
            extra={
                "data": conferencia.extrato.data.isoformat() if conferencia.extrato.data else None,
                "saldo_final": conferencia.extrato.saldo_final,
                "saldo_razao": conferencia.saldo_razao,
            },
        )


async def ultima_verificacao(session: AsyncSession) -> VerificacaoRazao | None:
    return await session.scalar(
        select(VerificacaoRazao).order_by(VerificacaoRazao.em.desc(), VerificacaoRazao.id.desc())
    )
