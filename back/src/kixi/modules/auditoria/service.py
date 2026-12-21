"""Interface pública do módulo auditoria.

Registo só de acrescento de todas as ações (RF-BKO-06, RNF-12, RNF-13).

**As escritas auditam-se sozinhas.** Cada tabela tem um trigger (`kixi_auditar`, migração
0002) que, na mesma transação de BD, regista ator, ação, entidade, antes/depois (só os
campos que mudaram), IP e id de correlação. Os dados pessoais e os segredos ficam
`"[omitido]"`. Não é preciso, nem possível, esquecer de auditar uma escrita.

Este módulo só serve para o que o trigger não vê:

- `com_acao(session, "aprovar_parametro")`: dá um nome de negócio às escritas de um caso
  de uso (sem ele, a ação é "criar", "alterar" ou "apagar");
- `registar_evento(...)`: ações que não escrevem em tabelas de negócio, como consultar os
  dados completos de um cliente (mockup B04) ou, no passo 3, entradas e falhas de login.

E para a manutenção da própria auditoria (migração 0012, job `kixi.auditoria.manter`):

- `garantir_particoes(...)`: partições mensais à frente, alerta se a DEFAULT tiver linhas e
  lista as partições fora da retenção de 10 anos (RNF-12; desanexar é decisão operacional);
- `selar(...)` / `verificar(...)`: selagem por hash encadeado (HMAC) e a sua verificação
  (`python -m kixi.cli verificar-auditoria`), ver `domain.py`.

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import base64
import json
import logging
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import Row, and_, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import CHAVE_SELO_DEV, chave_selo_valida, get_settings
from kixi.core.contexto import ATOR_ANONIMO, contexto_atual
from kixi.core.excecoes import ErroNegocio
from kixi.modules.auditoria import domain
from kixi.modules.auditoria.models import Auditoria
from kixi.modules.parametros.domain import PARAMETROS_AUDITORIA_PADRAO, ParametrosAuditoria

__all__ = [
    "ChaveSeloEmFalta",
    "EstadoSelagem",
    "FiltroAuditoria",
    "LinhaAuditoria",
    "PaginaAuditoria",
    "ResultadoParticoes",
    "ResultadoSelagem",
    "ResultadoVerificacao",
    "chave_do_selo",
    "com_acao",
    "estado_selagem",
    "garantir_particoes",
    "mensagem_ancora",
    "pesquisar",
    "publicar_ancora",
    "registar_evento",
    "selar",
    "url_bd_selo",
    "verificar",
]

_log = logging.getLogger("kixi.auditoria")

_REPOR_ACAO = text("SELECT set_config('kixi.acao', '', true)")


@asynccontextmanager
async def com_acao(session: AsyncSession, nome: str) -> AsyncIterator[None]:
    """As escritas feitas dentro do bloco ficam auditadas com a ação `nome`."""
    await session.execute(text("SELECT set_config('kixi.acao', :nome, true)"), {"nome": nome})
    try:
        yield
        await session.flush()  # o ORM adia as escritas; têm de chegar à BD com este nome
    except BaseException:
        # Repor mesmo que o chamador apanhe a exceção e continue a transação; se ela já
        # estiver abortada, o rollback leva o set_config, e o erro original é o que conta.
        with suppress(SQLAlchemyError):
            await session.execute(_REPOR_ACAO)
        raise
    await session.execute(_REPOR_ACAO)


async def registar_evento(
    session: AsyncSession,
    acao: str,
    entidade: str,
    entidade_id: str,
    detalhe: dict[str, Any] | None = None,
) -> None:
    """Regista uma ação sem escrita de negócio. Entra na transação da `session`: se ela
    for desfeita, o evento também é. `detalhe` passa pelo mesmo filtro de dados pessoais."""
    contexto = contexto_atual()
    await session.execute(
        text(
            "SELECT kixi_registar_evento(:ator, :acao, :entidade, :entidade_id, "
            "CAST(:detalhe AS jsonb), CAST(:ip AS inet), :correlacao)"
        ),
        {
            "ator": contexto.ator if contexto else ATOR_ANONIMO,
            "acao": acao,
            "entidade": entidade,
            "entidade_id": entidade_id,
            "detalhe": json.dumps(detalhe, default=str) if detalhe is not None else None,
            "ip": contexto.ip if contexto else None,
            "correlacao": contexto.id_correlacao if contexto else None,
        },
    )


# --- Consulta (O09, RF-BKO-06) --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FiltroAuditoria:
    """Filtros da pesquisa. `de` e `ate` limitam `em` ([de, ate)); os outros são exatos."""

    de: datetime | None = None
    ate: datetime | None = None
    ator: str | None = None
    acao: str | None = None
    entidade: str | None = None
    entidade_id: str | None = None


@dataclass(frozen=True, slots=True)
class LinhaAuditoria:
    id: uuid.UUID
    em: datetime
    ator: str
    acao: str
    entidade: str
    entidade_id: str
    antes: dict[str, Any] | None
    depois: dict[str, Any] | None
    ip: str | None
    id_correlacao: str | None


@dataclass(frozen=True, slots=True)
class PaginaAuditoria:
    de: datetime
    ate: datetime
    linhas: list[LinhaAuditoria]
    seguinte: tuple[datetime, uuid.UUID] | None  # (em, id) da última linha, se houver mais


def _intervalo(filtro: FiltroAuditoria, p: ParametrosAuditoria) -> tuple[datetime, datetime]:
    """O intervalo pedido, com os valores por omissão (últimos N dias) e o máximo de dias.
    Datas sem fuso são recusadas: o servidor não adivinha o fuso de quem pede."""
    for valor in (filtro.de, filtro.ate):
        if valor is not None and valor.tzinfo is None:
            raise ErroNegocio("data_invalida", "As datas têm de indicar o fuso horário.")
    ate = filtro.ate or datetime.now(UTC)
    de = filtro.de or ate - timedelta(days=p.consulta_dias_por_omissao)
    if de >= ate:
        raise ErroNegocio("intervalo_invalido", "O início tem de ser anterior ao fim.")
    if ate - de > timedelta(days=p.consulta_dias_max):
        raise ErroNegocio(
            "intervalo_grande",
            f"O intervalo máximo é de {p.consulta_dias_max} dias.",
        )
    return de, ate


async def pesquisar(
    session: AsyncSession,
    filtro: FiltroAuditoria,
    *,
    limite: int,
    depois_de: tuple[datetime, uuid.UUID] | None = None,
    parametros: ParametrosAuditoria = PARAMETROS_AUDITORIA_PADRAO,
) -> PaginaAuditoria:
    """Uma página da auditoria, da mais recente para a mais antiga (`em`, depois `id`).

    O intervalo é sempre limitado (o Postgres só lê as partições desses meses). A própria
    consulta fica na auditoria (`consultar_auditoria`, com os filtros), na mesma transação:
    quem chama faz commit. Os dados pessoais já foram omitidos pelo trigger na escrita."""
    de, ate = _intervalo(filtro, parametros)
    condicoes = [Auditoria.em >= de, Auditoria.em < ate]
    for coluna, valor in (
        (Auditoria.ator, filtro.ator),
        (Auditoria.acao, filtro.acao),
        (Auditoria.entidade, filtro.entidade),
        (Auditoria.entidade_id, filtro.entidade_id),
    ):
        if valor is not None:
            condicoes.append(coluna == valor)
    if depois_de is not None:
        em, ident = depois_de
        condicoes.append(or_(Auditoria.em < em, and_(Auditoria.em == em, Auditoria.id < ident)))
    linhas = list(
        (
            await session.scalars(
                select(Auditoria)
                .where(*condicoes)
                .order_by(Auditoria.em.desc(), Auditoria.id.desc())
                .limit(limite + 1)
            )
        ).all()
    )
    mais = len(linhas) > limite
    linhas = linhas[:limite]
    await registar_evento(
        session,
        "consultar_auditoria",
        "auditoria",
        "pesquisa",
        {
            "de": de.isoformat(),
            "ate": ate.isoformat(),
            "ator": filtro.ator,
            "acao": filtro.acao,
            "entidade": filtro.entidade,
            "entidade_id": filtro.entidade_id,
            "pagina_seguinte": depois_de is not None,
        },
    )
    return PaginaAuditoria(
        de=de,
        ate=ate,
        linhas=[
            LinhaAuditoria(
                id=a.id,
                em=a.em,
                ator=a.ator,
                acao=a.acao,
                entidade=a.entidade,
                entidade_id=a.entidade_id,
                antes=a.antes,
                depois=a.depois,
                ip=str(a.ip) if a.ip is not None else None,
                id_correlacao=a.id_correlacao,
            )
            for a in linhas
        ],
        seguinte=(linhas[-1].em, linhas[-1].id) if mais and linhas else None,
    )


# --- Partições mensais (0012) ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResultadoParticoes:
    criadas: int
    linhas_na_padrao: int
    fora_da_retencao: list[str]


async def garantir_particoes(
    session: AsyncSession, parametros: ParametrosAuditoria = PARAMETROS_AUDITORIA_PADRAO
) -> ResultadoParticoes:
    """Cria as partições do mês atual e dos seguintes (idempotente), alerta se a DEFAULT
    tiver linhas e lista as partições com mais de `retencao_anos` (só lista: desanexar e
    arquivar é decisão operacional; nada se apaga)."""
    criadas = (
        await session.execute(
            text("SELECT kixi_auditoria_garantir_particoes(:meses)"),
            {"meses": parametros.meses_particoes_futuras},
        )
    ).scalar_one()
    na_padrao = (
        await session.execute(text("SELECT kixi_auditoria_linhas_na_padrao()"))
    ).scalar_one()
    nomes = (
        (
            await session.execute(
                text(
                    "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
                    " WHERE i.inhparent = 'public.auditoria'::regclass"
                )
            )
        )
        .scalars()
        .all()
    )
    await session.commit()
    fora = domain.fora_da_retencao(nomes, datetime.now(UTC).date(), parametros.retencao_anos)
    if criadas:
        _log.info("auditoria: %d partições mensais criadas", criadas)
    if na_padrao:
        # Alerta (Loki/Sentry): falta a partição de algum mês. Ver o docstring da 0012.
        _log.critical(
            "auditoria: a partição DEFAULT tem %d linhas; criar a partição do mês em falta",
            na_padrao,
        )
    if fora:
        _log.warning(
            "auditoria: %d partições com mais de %d anos (desanexar e arquivar): %s",
            len(fora),
            parametros.retencao_anos,
            ", ".join(fora),
        )
    return ResultadoParticoes(criadas=criadas, linhas_na_padrao=na_padrao, fora_da_retencao=fora)


# --- Selagem por hash encadeado (0012) ------------------------------------------------------

# Trinco (advisory lock) da selagem: duas execuções em paralelo não fazem dois selos com o
# mesmo número; a segunda desiste em vez de esperar.
_TRINCO_SELO = int.from_bytes(b"kixiselo", "big")

# SQL literal (sem montagem em tempo de execução): os valores vão sempre como parâmetros.
_SQL_A_SELAR = text(
    "SELECT id, ator, acao, entidade, entidade_id, antes::text AS antes,"
    " depois::text AS depois, ip::text AS ip, id_correlacao, em FROM auditoria"
    " WHERE id > :depois AND id < :limite ORDER BY id LIMIT :n"
)
_SQL_DO_SELO = text(
    "SELECT id, ator, acao, entidade, entidade_id, antes::text AS antes,"
    " depois::text AS depois, ip::text AS ip, id_correlacao, em FROM auditoria"
    " WHERE id > :depois AND id <= :fim ORDER BY id"
)


class ChaveSeloEmFalta(RuntimeError):
    """Fora de dev, sem `KIXI_CHAVE_SELO_AUDITORIA` válida não se sela nem se verifica; sem
    `KIXI_DATABASE_URL_SELO`, não se sela."""


def url_bd_selo() -> str:
    """A ligação do papel `kixi_selador` (M2): o único com INSERT em `auditoria_selo`. Em
    dev, sem ela, a ligação normal; fora de dev, obrigatória para selar."""
    settings = get_settings()
    if settings.database_url_selo:
        return settings.database_url_selo.get_secret_value()
    if settings.ambiente == "dev":
        return settings.database_url
    raise ChaveSeloEmFalta("KIXI_DATABASE_URL_SELO em falta (papel kixi_selador)")


def chave_do_selo() -> bytes:
    """A chave do HMAC. Em dev, sem configuração, a de dev; fora de dev, obrigatória."""
    settings = get_settings()
    valor = (
        settings.chave_selo_auditoria.get_secret_value() if settings.chave_selo_auditoria else ""
    )
    if not chave_selo_valida(valor):
        if settings.ambiente == "dev":
            return base64.b64decode(CHAVE_SELO_DEV)
        raise ChaveSeloEmFalta(
            "KIXI_CHAVE_SELO_AUDITORIA em falta ou inválida (32 bytes aleatórios em base64)"
        )
    return base64.b64decode(valor)


@dataclass(frozen=True, slots=True)
class ResultadoSelagem:
    ocupado: bool = False  # outra selagem estava a correr
    selos: list[int] = field(default_factory=list)
    linhas: int = 0
    ultimo_hash: str | None = None  # âncora: o hash encadeado do último selo (hex)


def _linha(registo: Row[Any]) -> domain.LinhaAuditoria:
    return domain.LinhaAuditoria(**registo._mapping)


def _selo(registo: Row[Any]) -> domain.Selo:
    m = registo._mapping
    return domain.Selo(
        numero=m["numero"],
        id_inicio=m["id_inicio"],
        id_fim=m["id_fim"],
        n_linhas=m["n_linhas"],
        hash_bloco=bytes(m["hash_bloco"]),
        hash_anterior=bytes(m["hash_anterior"]),
        hash_encadeado=bytes(m["hash_encadeado"]),
        chave_id=m["chave_id"],
        versao_formato=m["versao_formato"],
    )


async def _limite_selagem(session: AsyncSession, margem_segundos: int) -> uuid.UUID:
    """Só se selam ids abaixo deste: mais velhos que a margem e anteriores ao início da
    transação aberta mais antiga que já escreveu (pode ainda fazer COMMIT de linhas com ids
    mais baixos que os já visíveis). Lê-se ANTES das linhas.

    As transações abertas vêm de `kixi_auditoria_transacoes_abertas()` (0014; SECURITY
    DEFINER do dono, que só devolve o instante): o kixi_selador não vê as sessões dos outros
    papéis. Se o dono não tiver `pg_read_all_stats`, só a margem protege (aviso)."""
    instante, ve_todas = (
        await session.execute(
            text(
                "SELECT least(clock_timestamp() - make_interval(secs => :margem),"
                " t.inicio_mais_antigo), t.ve_todas"
                " FROM kixi_auditoria_transacoes_abertas() t"
            ),
            {"margem": margem_segundos},
        )
    ).one()
    if not ve_todas:
        _log.warning(
            "auditoria: o dono da BD não tem pg_read_all_stats; a selagem só conta com a"
            " margem de %d s para as transações de outros papéis",
            margem_segundos,
        )
    return domain.limite_uuid7(instante)


async def selar(
    session: AsyncSession,
    chave: bytes,
    parametros: ParametrosAuditoria = PARAMETROS_AUDITORIA_PADRAO,
    *,
    margem_segundos: int | None = None,
) -> ResultadoSelagem:
    """Sela, por ordem de id, as linhas ainda não seladas, em blocos de até
    `linhas_por_bloco` (no máximo `blocos_por_execucao` por execução). Idempotente: sem
    linhas novas, não faz nada. Não serializa as escritas da auditoria (só um advisory lock
    entre selagens). Faz commit."""
    margem = parametros.margem_selagem_segundos if margem_segundos is None else margem_segundos
    trinco = await session.execute(
        text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _TRINCO_SELO}
    )
    if not trinco.scalar_one():
        await session.rollback()
        return ResultadoSelagem(ocupado=True)

    limite = await _limite_selagem(session, margem)
    ultimo = (
        await session.execute(
            text(
                "SELECT numero, id_fim, hash_encadeado FROM auditoria_selo"
                " ORDER BY numero DESC LIMIT 1"
            )
        )
    ).first()
    numero = ultimo.numero if ultimo else 0
    depois = ultimo.id_fim if ultimo else domain.UUID_ZERO
    anterior = bytes(ultimo.hash_encadeado) if ultimo else domain.HASH_GENESE

    selos: list[int] = []
    linhas_seladas = 0
    for _ in range(parametros.blocos_por_execucao):
        linhas = [
            _linha(r)
            for r in await session.execute(
                _SQL_A_SELAR,
                {"depois": depois, "limite": limite, "n": parametros.linhas_por_bloco},
            )
        ]
        if not linhas:
            break
        selo = domain.novo_selo(chave, numero + 1, linhas, anterior)
        await session.execute(
            text(
                "INSERT INTO auditoria_selo (numero, id_inicio, id_fim, n_linhas, hash_bloco,"
                " hash_anterior, hash_encadeado, chave_id, versao_formato) VALUES (:numero,"
                " :id_inicio, :id_fim, :n_linhas, :hash_bloco, :hash_anterior,"
                " :hash_encadeado, :chave_id, :versao_formato)"
            ),
            {
                "numero": selo.numero,
                "id_inicio": selo.id_inicio,
                "id_fim": selo.id_fim,
                "n_linhas": selo.n_linhas,
                "hash_bloco": selo.hash_bloco,
                "hash_anterior": selo.hash_anterior,
                "hash_encadeado": selo.hash_encadeado,
                "chave_id": selo.chave_id,
                "versao_formato": selo.versao_formato,
            },
        )
        numero, depois, anterior = selo.numero, selo.id_fim, selo.hash_encadeado
        selos.append(selo.numero)
        linhas_seladas += selo.n_linhas
        if selo.n_linhas < parametros.linhas_por_bloco:
            break
    await session.commit()
    if selos:
        # Âncora externa: o hash do último selo vai para os logs (Loki, fora da BD). Quem
        # controla a BD não consegue apagar os últimos selos sem a âncora o denunciar.
        _log.info(
            "auditoria: selos %d a %d (%d linhas); último hash %s",
            selos[0],
            selos[-1],
            linhas_seladas,
            anterior.hex(),
        )
    return ResultadoSelagem(
        selos=selos, linhas=linhas_seladas, ultimo_hash=anterior.hex() if selos else None
    )


@dataclass(frozen=True, slots=True)
class ResultadoVerificacao:
    ok: bool
    selos_verificados: int
    linhas_verificadas: int
    ultimo_selo: int | None = None
    ultimo_hash: str | None = None
    primeiro_adulterado: int | None = None  # número do primeiro selo com problema
    intervalo_adulterado: tuple[str, str] | None = None  # ids (exclusive, inclusive]
    motivo: str | None = None
    linhas_por_selar: int = 0


async def verificar(
    session: AsyncSession,
    chave: bytes,
    desde: int = 1,
    ancora: tuple[int, str] | None = None,
) -> ResultadoVerificacao:
    """Recalcula a cadeia a partir do selo `desde` (o anterior serve de base: usar depois de
    desanexar partições fora da retenção) e devolve o primeiro bloco adulterado. Só lê.

    `ancora` = (número, hash hex) publicado fora da VPS (M3): a cadeia tem de conter esse
    selo com esse hash encadeado. Apanha quem apaga os últimos selos e linhas (a cadeia que
    sobra continua coerente) ou refaz a cadeia com a chave."""
    base = None
    if desde > 1:
        base = (
            await session.execute(
                text("SELECT * FROM auditoria_selo WHERE numero = :n"), {"n": desde - 1}
            )
        ).first()
        if base is None:
            return ResultadoVerificacao(
                ok=False,
                selos_verificados=0,
                linhas_verificadas=0,
                primeiro_adulterado=desde - 1,
                motivo="selo de base em falta",
            )
    depois = base.id_fim if base else domain.UUID_ZERO
    anterior = bytes(base.hash_encadeado) if base else domain.HASH_GENESE
    esperado = desde
    verificados = linhas_total = 0
    ancora_confere: bool | None = None
    if ancora is not None and base is not None and ancora[0] == desde - 1:
        ancora_confere = anterior.hex() == ancora[1].lower()
    selos: Sequence[Row[Any]] = (
        await session.execute(
            text("SELECT * FROM auditoria_selo WHERE numero >= :n ORDER BY numero"), {"n": desde}
        )
    ).all()
    for registo in selos:
        selo = _selo(registo)
        linhas = [
            _linha(r)
            for r in await session.execute(
                _SQL_DO_SELO,
                {"depois": depois, "fim": selo.id_fim},
            )
        ]
        problema = domain.problema_do_selo(chave, selo, linhas, anterior, esperado)
        if problema is not None:
            return ResultadoVerificacao(
                ok=False,
                selos_verificados=verificados,
                linhas_verificadas=linhas_total,
                primeiro_adulterado=selo.numero,
                intervalo_adulterado=(str(depois), str(selo.id_fim)),
                motivo=problema,
            )
        if ancora is not None and selo.numero == ancora[0]:
            ancora_confere = selo.hash_encadeado.hex() == ancora[1].lower()
        verificados += 1
        linhas_total += selo.n_linhas
        esperado += 1
        depois, anterior = selo.id_fim, selo.hash_encadeado
    ultimo = esperado - 1 if verificados or base else None
    if ancora is not None and not ancora_confere:
        motivo = (
            f"o selo âncora {ancora[0]} não existe na cadeia (último: {ultimo}): selos apagados"
            if ancora_confere is None
            else f"o selo {ancora[0]} não tem o hash da âncora: cadeia refeita"
        )
        return ResultadoVerificacao(
            ok=False,
            selos_verificados=verificados,
            linhas_verificadas=linhas_total,
            ultimo_selo=ultimo,
            primeiro_adulterado=ancora[0],
            motivo=motivo,
        )
    por_selar = (
        await session.execute(
            text("SELECT count(*) FROM auditoria WHERE id > :depois"), {"depois": depois}
        )
    ).scalar_one()
    return ResultadoVerificacao(
        ok=True,
        selos_verificados=verificados,
        linhas_verificadas=linhas_total,
        ultimo_selo=ultimo,
        ultimo_hash=anterior.hex() if ultimo is not None else None,
        linhas_por_selar=por_selar,
    )


# --- Estado e âncora externa (revisão pós-S6, M2 d e M3) ----------------------------------


@dataclass(frozen=True, slots=True)
class EstadoSelagem:
    ultimo_numero: int | None
    ultimo_hash: str | None
    ultimo_selado_em: datetime | None
    chave_id: str | None
    linhas_por_selar: int


async def estado_selagem(session: AsyncSession) -> EstadoSelagem:
    """O último selo e as linhas ainda por selar (métricas e âncora). Só lê."""
    ultimo = (
        await session.execute(
            text(
                "SELECT numero, id_fim, hash_encadeado, selado_em, chave_id FROM auditoria_selo"
                " ORDER BY numero DESC LIMIT 1"
            )
        )
    ).first()
    por_selar = (
        await session.execute(
            text("SELECT count(*) FROM auditoria WHERE id > :depois"),
            {"depois": ultimo.id_fim if ultimo else domain.UUID_ZERO},
        )
    ).scalar_one()
    return EstadoSelagem(
        ultimo_numero=ultimo.numero if ultimo else None,
        ultimo_hash=bytes(ultimo.hash_encadeado).hex() if ultimo else None,
        ultimo_selado_em=ultimo.selado_em if ultimo else None,
        chave_id=ultimo.chave_id if ultimo else None,
        linhas_por_selar=por_selar,
    )


def mensagem_ancora(estado: EstadoSelagem) -> dict[str, Any]:
    """O que sai da VPS: só o número, o hash e metadados (nenhum dado da auditoria)."""
    return {
        "origem": "kixi-auditoria",
        "versao_formato": domain.VERSAO_FORMATO,
        "numero": estado.ultimo_numero,
        "hash": estado.ultimo_hash,
        "selado_em": estado.ultimo_selado_em.isoformat() if estado.ultimo_selado_em else None,
        "chave_id": estado.chave_id,
        "publicado_em": datetime.now(UTC).isoformat(),
    }


async def publicar_ancora(
    estado: EstadoSelagem,
    url: str,
    token: str | None = None,
    transporte: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """POST JSON da âncora (M3). Devolve False (e regista) se falhar: a selagem já está
    feita; a próxima execução volta a publicar. Nunca regista o URL nem o token."""
    if estado.ultimo_numero is None:
        return False
    cabecalhos = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with httpx.AsyncClient(
            transport=transporte, timeout=10, follow_redirects=False
        ) as cliente:
            resposta = await cliente.post(url, json=mensagem_ancora(estado), headers=cabecalhos)
        resposta.raise_for_status()
    except httpx.HTTPError as erro:
        _log.error(
            "auditoria: a âncora do selo %d não foi publicada (%s)",
            estado.ultimo_numero,
            type(erro).__name__,
        )
        return False
    _log.info(
        "auditoria: âncora publicada (selo %d, hash %s)", estado.ultimo_numero, estado.ultimo_hash
    )
    return True
