"""Recifragem das colunas cifradas por campo (RNF-07): `python -m kixi.cli recifrar-campos`.

Passa para o formato atual de `core/cifra.py` (AAD com o id da linha, versão de chave atual)
todos os cifrados que ainda não estão nele. Por lotes, por ordem de id (keyset), cada lote
numa transação com `SELECT ... FOR UPDATE`. Idempotente e reexecutável: só toca nas linhas
cujo cabeçalho não é o atual; se parar a meio, a execução seguinte continua.

- Auditado: o trigger de auditoria regista cada UPDATE com a ação `recifrar_campos` e o ator
  do contexto (a coluna bytea sai como `[omitido]`).
- Nada de valores nem ids nos logs: só contagens por tabela e coluna.
- Uma linha que não se decifra (adulterada, chave errada, formato antigo fora de dev) fica
  como está e conta como falhada.
- Colunas protegidas por triggers de imutabilidade (`CampoCifrado.gatilhos_a_suspender`,
  ex.: o segredo do sorteio da kixikila): o trigger desliga-se com `ALTER TABLE ... DISABLE
  TRIGGER` dentro da transação do lote e volta ao estado anterior antes do COMMIT (o DDL é
  transacional: nenhuma outra sessão o vê desligado). Isto exige o dono da tabela
  (`kixi_migracao`, que entra como `kixi_owner`); o `kixi_app` não consegue. Revisão de
  segurança pós-S6 (B2):
    * se o trigger já estiver desligado (ou não existir), recusa-se: alguém o desligou fora
      deste comando e isso tem de ser investigado, não escondido;
    * o `ALTER TABLE` espera no máximo `lock_timeout` (5 s) pelo trinco da tabela, com
      algumas tentativas; depois desiste com `RecifragemRecusada` (sem SQL na mensagem);
    * cada lote com o trigger suspenso fica na auditoria (`registar_evento`), na mesma
      transação.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from sqlalchemy import (
    LargeBinary,
    Uuid,
    bindparam,
    column,
    exists,
    func,
    select,
    table,
    text,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import (
    CampoCifrado,
    ChaveInvalida,
    cabecalho_atual,
    cifrar,
    decifrar,
)

_log = logging.getLogger("kixi.recifragem")

ACAO = "recifrar_campos"
ACAO_TRIGGER_SUSPENSO = "recifrar_campos_trigger_suspenso"
LOTE_POR_OMISSAO = 500
TENTATIVAS_TRINCO = 3
ESPERA_TRINCO = "5s"  # lock_timeout do ALTER TABLE
_ESPERA_ENTRE_TENTATIVAS = 1.0  # segundos
_IDENTIFICADOR = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_ID_MINIMO = uuid.UUID(int=0)
# pg_trigger.tgenabled -> como voltar a ligar. 'D' (desligado) nunca chega aqui: recusa-se.
_REPOR = {"O": "ENABLE TRIGGER", "A": "ENABLE ALWAYS TRIGGER", "R": "ENABLE REPLICA TRIGGER"}
_SQLSTATE_TRINCO = "55P03"  # lock_not_available (lock_timeout)

# A assinatura de `auditoria.service.registar_evento` (injetada pela CLI: o core não importa
# módulos).
RegistarEvento = Callable[[AsyncSession, str, str, str, dict[str, Any] | None], Awaitable[None]]


class RecifragemRecusada(RuntimeError):
    """A recifragem de uma coluna não pode avançar (papel sem ser o dono, trigger já
    desligado ou em falta, trinco da tabela ocupado). A mensagem não leva SQL nem valores."""


class _TrincoOcupado(Exception):
    pass


@dataclass(slots=True)
class ResultadoRecifragem:
    tabela: str
    coluna: str
    recifradas: int = 0
    falhadas: int = 0


def _validar(campo: CampoCifrado) -> None:
    # Os nomes vêm de constantes do código, mas entram em SQL: só identificadores simples.
    for nome in (campo.tabela, campo.coluna, *campo.gatilhos_a_suspender):
        if not _IDENTIFICADOR.fullmatch(nome):
            raise ValueError(f"identificador inválido: {nome!r}")


def _sqlstate(erro: DBAPIError) -> str | None:
    for origem in (erro.orig, getattr(erro.orig, "__cause__", None)):
        codigo = getattr(origem, "sqlstate", None) or getattr(origem, "pgcode", None)
        if codigo:
            return str(codigo)
    return None


async def _estados_gatilhos(session: AsyncSession, campo: CampoCifrado) -> dict[str, str]:
    """O estado de cada trigger; recusa se algum faltar ou já estiver desligado."""
    linhas = await session.execute(
        text(
            "SELECT tgname::text, tgenabled::text FROM pg_trigger"
            " WHERE tgrelid = to_regclass(:tabela) AND tgname = ANY(:nomes)"
        ),
        {"tabela": campo.tabela, "nomes": list(campo.gatilhos_a_suspender)},
    )
    estados: dict[str, str] = {nome: estado for nome, estado in linhas.all()}
    for nome in campo.gatilhos_a_suspender:
        estado = estados.get(nome)
        if estado not in _REPOR:
            situacao = "não existe" if estado is None else "já está desligado"
            _log.warning(
                "recifragem de %s.%s recusada: o trigger %s %s",
                campo.tabela,
                campo.coluna,
                nome,
                situacao,
            )
            raise RecifragemRecusada(
                f"{campo.tabela}.{campo.coluna}: o trigger {nome} {situacao}; "
                "investigar e repô-lo antes de recifrar"
            )
    return estados


async def _suspender_gatilhos(session: AsyncSession, campo: CampoCifrado) -> dict[str, str]:
    estados = await _estados_gatilhos(session, campo)
    await session.execute(
        text("SELECT set_config('lock_timeout', :espera, true)"), {"espera": ESPERA_TRINCO}
    )
    for nome in estados:
        try:
            # DDL não aceita parâmetros; identificadores validados por _validar.
            ddl = f"ALTER TABLE {campo.tabela} DISABLE TRIGGER {nome}"
            await session.execute(text(ddl))  # nosemgrep
        except DBAPIError as erro:
            await session.rollback()
            if _sqlstate(erro) == _SQLSTATE_TRINCO:
                raise _TrincoOcupado from erro
            raise RecifragemRecusada(
                f"{campo.tabela}.{campo.coluna}: só o dono da tabela pode suspender o trigger "
                f"{nome} (correr como kixi_migracao)"
            ) from erro
    # O resto do lote (trincos das linhas) já não espera pela tabela: volta ao normal.
    await session.execute(text("SET LOCAL lock_timeout = DEFAULT"))
    return estados


async def _repor_gatilhos(
    session: AsyncSession, campo: CampoCifrado, estados: dict[str, str]
) -> None:
    for nome, estado in estados.items():
        # DDL não aceita parâmetros; identificadores validados por _validar.
        ddl = f"ALTER TABLE {campo.tabela} {_REPOR[estado]} {nome}"
        await session.execute(text(ddl))  # nosemgrep


async def recifrar_campo(
    session: AsyncSession,
    campo: CampoCifrado,
    lote: int = LOTE_POR_OMISSAO,
    *,
    registar_evento: RegistarEvento,
) -> ResultadoRecifragem:
    """Recifra a coluna `campo` no formato atual. Faz COMMIT por lote."""
    _validar(campo)
    if lote < 1:
        raise ValueError("o lote tem de ser positivo")
    resultado = ResultadoRecifragem(campo.tabela, campo.coluna)
    tabela, coluna = campo.tabela, campo.coluna
    # SQL construído pelo SQLAlchemy (identificadores citados; valores por parâmetro).
    t = table(tabela, column("id", Uuid()), column(coluna, LargeBinary()))
    id_, dados_ = t.c.id, t.c[coluna]
    pendentes_depois = (
        dados_.is_not(None)
        & (func.substring(dados_, 1, 2) != bindparam("cabecalho", type_=LargeBinary()))
        & (id_ > bindparam("ultimo", type_=Uuid()))
    )
    selecionar = (
        select(id_, dados_)
        .where(pendentes_depois)
        .order_by(id_)
        .limit(bindparam("lote"))
        .with_for_update()
    )
    existe = select(exists().where(pendentes_depois))
    atualizar = (
        update(t)
        .where(id_ == bindparam("b_id", type_=Uuid()))
        .values({coluna: bindparam("novo", type_=LargeBinary())})
    )
    if campo.gatilhos_a_suspender:
        # Antes de começar: um trigger já desligado ou em falta pára tudo (B2).
        await _estados_gatilhos(session, campo)
        await session.rollback()
    ultimo = _ID_MINIMO
    while True:
        parametros = {"cabecalho": cabecalho_atual(), "ultimo": ultimo}
        if campo.gatilhos_a_suspender and not await session.scalar(existe, parametros):
            # Sem nada para fazer, não se pede o trinco da tabela (nem o papel de dono).
            await session.commit()
            break
        estados: dict[str, str] = {}
        for tentativa in range(1, TENTATIVAS_TRINCO + 1):
            await session.execute(
                text("SELECT set_config('kixi.acao', :acao, true)"), {"acao": ACAO}
            )
            if not campo.gatilhos_a_suspender:
                break
            try:
                # O trinco da tabela (ALTER TABLE) antes dos das linhas: sem inversão de ordem.
                estados = await _suspender_gatilhos(session, campo)
                break
            except _TrincoOcupado:
                _log.warning(
                    "recifragem de %s.%s: tabela ocupada (tentativa %d de %d)",
                    tabela,
                    coluna,
                    tentativa,
                    TENTATIVAS_TRINCO,
                )
                if tentativa == TENTATIVAS_TRINCO:
                    raise RecifragemRecusada(
                        f"{tabela}.{coluna}: a tabela esteve ocupada em {TENTATIVAS_TRINCO}"
                        " tentativas; tentar outra vez mais tarde"
                    ) from None
                await asyncio.sleep(_ESPERA_ENTRE_TENTATIVAS)
        linhas = (await session.execute(selecionar, {**parametros, "lote": lote})).all()
        if not linhas:
            await session.rollback()  # desfaz também a suspensão dos triggers
            break
        ultimo = linhas[-1][0]
        novos = []
        for id_linha, dados in linhas:
            try:
                valor = decifrar(dados, campo.campo, id_linha=id_linha)
            except (InvalidTag, ChaveInvalida, UnicodeDecodeError):
                resultado.falhadas += 1
                continue
            novos.append({"b_id": id_linha, "novo": cifrar(valor, campo.campo, id_linha=id_linha)})
        if novos:
            await session.execute(atualizar, novos)
        if estados:
            await registar_evento(
                session,
                ACAO_TRIGGER_SUSPENSO,
                tabela,
                ",".join(estados),
                {"coluna": coluna, "linhas_recifradas": len(novos), "estado_reposto": estados},
            )
        await _repor_gatilhos(session, campo, estados)
        await session.commit()
        resultado.recifradas += len(novos)
    _log.info(
        "recifragem de %s.%s: %d recifradas, %d falhadas",
        tabela,
        coluna,
        resultado.recifradas,
        resultado.falhadas,
    )
    return resultado
