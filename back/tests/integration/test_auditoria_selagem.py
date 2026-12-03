"""Selagem da auditoria por hash encadeado (RNF-12; recomendação da revisão de segurança S0):
selar, verificar, detetar adulteração feita por quem controla a BD, idempotência,
transações abertas e corridas entre selagens.

Cada teste usa uma BD própria (`engine_isolado`): a selagem cobre todas as linhas da BD.
"""

import argparse
import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from kixi import cli
from kixi.core.db import SessaoKixi, uuid7
from kixi.modules.auditoria.service import (
    ResultadoSelagem,
    chave_do_selo,
    estado_selagem,
    publicar_ancora,
    selar,
    verificar,
)
from kixi.modules.parametros.domain import ParametrosAuditoria

pytestmark = pytest.mark.integration

BLOCOS_DE_7 = ParametrosAuditoria(linhas_por_bloco=7)


@pytest.fixture
def sessoes(engine_isolado: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine_isolado, expire_on_commit=False, sync_session_class=SessaoKixi)


@pytest.fixture
async def sessao(sessoes: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessoes() as s:
        yield s


async def _eventos(engine: AsyncEngine, n: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT kixi_registar_evento('job:teste', 'evento_teste', 'teste', g::text,"
                " jsonb_build_object('n', g), '10.0.0.1', NULL) FROM generate_series(1, :n) g"
            ),
            {"n": n},
        )
    await asyncio.sleep(0.005)  # o limite da selagem é ao milissegundo


async def _total(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT count(*) FROM auditoria"))).scalar_one()


async def _selar(
    sessoes: async_sessionmaker[AsyncSession], parametros: ParametrosAuditoria = BLOCOS_DE_7
) -> ResultadoSelagem:
    async with sessoes() as s:
        return await selar(s, chave_do_selo(), parametros, margem_segundos=0)


async def test_selar_e_verificar(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 20)
    total = await _total(engine_isolado)

    selagem = await _selar(sessoes)
    assert selagem.linhas == total
    assert selagem.selos == list(range(1, -(-total // 7) + 1))  # blocos de 7

    resultado = await verificar(sessao, chave_do_selo())
    assert resultado.ok, resultado.motivo
    assert resultado.selos_verificados == len(selagem.selos)
    assert resultado.linhas_verificadas == total
    assert resultado.linhas_por_selar == 0
    assert resultado.ultimo_hash == selagem.ultimo_hash


async def test_selagem_e_idempotente(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 5)
    primeira = await _selar(sessoes)
    assert primeira.selos
    segunda = await _selar(sessoes)
    assert segunda.selos == [] and segunda.linhas == 0

    await _eventos(engine_isolado, 3)  # só as linhas novas
    terceira = await _selar(sessoes)
    assert terceira.linhas == 3
    assert terceira.selos == [primeira.selos[-1] + 1]
    assert (await verificar(sessao, chave_do_selo())).ok


async def _adulterar(engine: AsyncEngine, sql: str, **parametros: object) -> None:
    """Como superutilizador (quem controla a BD): desliga o trigger só de acrescento só
    dentro desta transação."""
    async with engine.begin() as conn:
        await conn.execute(
            text("ALTER TABLE auditoria DISABLE TRIGGER trg_auditoria_so_acrescento")
        )
        await conn.execute(text(sql), parametros)
        await conn.execute(
            text("ALTER TABLE auditoria ENABLE ALWAYS TRIGGER trg_auditoria_so_acrescento")
        )


async def _id_do_bloco(engine: AsyncEngine, numero: int) -> str:
    async with engine.connect() as conn:
        return (
            await conn.execute(
                text(
                    "SELECT a.id::text FROM auditoria a, auditoria_selo s WHERE s.numero = :n"
                    " AND a.id > coalesce((SELECT id_fim FROM auditoria_selo"
                    "                      WHERE numero = :n - 1), '00000000-0000-0000-0000-"
                    "000000000000') AND a.id <= s.id_fim ORDER BY a.id OFFSET 3 LIMIT 1"
                ),
                {"n": numero},
            )
        ).scalar_one()


@pytest.mark.parametrize(
    ("sql", "motivo"),
    [
        ("UPDATE auditoria SET ator = 'kixi_operador:outro' WHERE id = CAST(:id AS uuid)", "hash"),
        ("UPDATE auditoria SET depois = '{}' WHERE id = CAST(:id AS uuid)", "hash"),
        ("DELETE FROM auditoria WHERE id = CAST(:id AS uuid)", "linhas"),
        # Uma linha "esquecida" acrescentada no meio de um intervalo já selado.
        (
            "INSERT INTO auditoria (id, ator, acao, entidade, entidade_id, em)"
            " SELECT CAST(overlay(CAST(:id AS uuid)::text PLACING 'ffff' FROM 33) AS uuid),"
            " 'kixi_operador:falso', 'aprovar_lote', 'lote', 'x', em"
            " FROM auditoria WHERE id = CAST(:id AS uuid)",
            "linhas",
        ),
    ],
    ids=["alterar-ator", "alterar-depois", "apagar", "inserir"],
)
async def test_adulteracao_aponta_o_primeiro_bloco_adulterado(
    engine_isolado: AsyncEngine,
    sessoes: async_sessionmaker[AsyncSession],
    sessao: AsyncSession,
    sql: str,
    motivo: str,
) -> None:
    await _eventos(engine_isolado, 30)
    selagem = await _selar(sessoes)
    assert len(selagem.selos) >= 4

    await _adulterar(engine_isolado, sql, id=await _id_do_bloco(engine_isolado, 2))

    resultado = await verificar(sessao, chave_do_selo())
    assert not resultado.ok
    assert resultado.primeiro_adulterado == 2
    assert resultado.selos_verificados == 1
    assert motivo in (resultado.motivo or "")


async def test_selo_forjado_ou_apagado_quebra_a_cadeia(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 30)
    await _selar(sessoes)
    # Quem controla a BD mas não tem a chave: altera a linha e "atualiza" o hash do bloco.
    async with engine_isolado.begin() as conn:
        trigger = "TRIGGER trg_auditoria_selo_so_acrescento"
        await conn.execute(text(f"ALTER TABLE auditoria_selo DISABLE {trigger}"))
        await conn.execute(
            text("UPDATE auditoria_selo SET hash_bloco = sha256('falso') WHERE numero = 3")
        )
        await conn.execute(text(f"ALTER TABLE auditoria_selo ENABLE ALWAYS {trigger}"))
    resultado = await verificar(sessao, chave_do_selo())
    assert (resultado.primeiro_adulterado, resultado.ok) == (3, False)
    assert "HMAC" in (resultado.motivo or "")


async def test_bd_so_aceita_o_selo_seguinte_e_nao_o_deixa_alterar(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    await _eventos(engine_isolado, 3)
    await _selar(sessoes)
    for sql in (
        # Número a saltar e hash anterior errado.
        "INSERT INTO auditoria_selo (numero, id_inicio, id_fim, n_linhas, hash_bloco,"
        " hash_anterior, hash_encadeado, chave_id, versao_formato) SELECT numero + 2,"
        " gen_random_uuid(), 'ffffffff-ffff-ffff-ffff-ffffffffffff', 1, hash_bloco,"
        " hash_encadeado, hash_encadeado, 'x', 1 FROM auditoria_selo ORDER BY numero DESC LIMIT 1",
        "INSERT INTO auditoria_selo (numero, id_inicio, id_fim, n_linhas, hash_bloco,"
        " hash_anterior, hash_encadeado, chave_id, versao_formato) SELECT numero + 1,"
        " 'fffffffe-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 1,"
        " hash_bloco, hash_bloco, hash_encadeado, 'x', 1"
        " FROM auditoria_selo ORDER BY numero DESC LIMIT 1",
        "UPDATE auditoria_selo SET n_linhas = n_linhas",
        "DELETE FROM auditoria_selo",
        "TRUNCATE auditoria_selo",
    ):
        with pytest.raises(DBAPIError, match=r"cadeia|só de acrescento|não existe"):
            async with engine_isolado.begin() as conn:
                await conn.execute(text(sql))


async def test_transacao_aberta_nao_e_ultrapassada(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    """Uma transação aberta já escreveu uma linha (id baixo) e ainda não fez COMMIT; entretanto
    outras linhas com ids mais altos ficam visíveis. A selagem não pode passar por cima dela,
    senão a linha aparecia depois dentro de um intervalo selado (falso alarme, ou perdida)."""
    lenta = await engine_isolado.connect()
    transacao = await lenta.begin()
    marca = str(uuid7())
    await lenta.execute(
        text("SELECT kixi_registar_evento('job:lento', 'lento', 'teste', :m, NULL, NULL, NULL)"),
        {"m": marca},
    )
    await asyncio.sleep(0.005)
    await _eventos(engine_isolado, 10)  # visíveis, com ids depois da linha da transação aberta
    total = await _total(engine_isolado) + 1  # + a linha da transação aberta

    durante = await _selar(sessoes)
    async with engine_isolado.connect() as conn:
        selado_ate = (
            await conn.execute(
                text("SELECT id_fim::text FROM auditoria_selo ORDER BY numero DESC LIMIT 1")
            )
        ).scalar()
        depois_da_lenta = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM auditoria WHERE ator = 'job:teste'"
                    " AND id <= CAST(:fim AS uuid)"
                ),
                {"fim": selado_ate or "00000000-0000-0000-0000-000000000000"},
            )
        ).scalar_one()
    assert depois_da_lenta == 0, "selou linhas posteriores a uma transação ainda aberta"

    await transacao.commit()
    await lenta.close()
    await asyncio.sleep(0.005)
    depois = await _selar(sessoes)
    assert durante.linhas + depois.linhas == total  # tudo selado, uma só vez
    resultado = await verificar(sessao, chave_do_selo())
    assert resultado.ok, resultado.motivo
    assert resultado.linhas_por_selar == 0


async def test_duas_selagens_em_paralelo(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 50)
    total = await _total(engine_isolado)

    resultados = await asyncio.gather(*(_selar(sessoes) for _ in range(4)))
    assert sum(r.linhas for r in resultados) == total  # cada linha selada uma só vez
    numeros = sorted(n for r in resultados for n in r.selos)
    assert numeros == list(range(1, len(numeros) + 1))
    assert (await verificar(sessao, chave_do_selo())).ok


async def test_selagem_ocupada_desiste_sem_esperar(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    await _eventos(engine_isolado, 3)
    async with engine_isolado.connect() as outra:
        await outra.execute(
            text("SELECT pg_advisory_lock(:k)"), {"k": int.from_bytes(b"kixiselo", "big")}
        )
        resultado = await _selar(sessoes)
        assert resultado.ocupado and resultado.selos == []
    assert (await _selar(sessoes)).selos  # libertado o trinco, sela


async def test_cli_verificar_auditoria(
    engine_isolado: AsyncEngine,
    sessoes: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _eventos(engine_isolado, 10)
    await _selar(sessoes)
    monkeypatch.setattr(cli, "SessionLocal", sessoes)
    assert await cli._verificar_auditoria(argparse.Namespace(desde=1, ancora=None)) == 0
    assert "Íntegra" in capsys.readouterr().out

    await _adulterar(
        engine_isolado,
        "UPDATE auditoria SET acao = 'outra' WHERE id = CAST(:id AS uuid)",
        id=await _id_do_bloco(engine_isolado, 1),
    )
    assert await cli._verificar_auditoria(argparse.Namespace(desde=1, ancora=None)) == 1
    assert "ADULTERADO: selo 1" in capsys.readouterr().out


# --- Revisão de segurança pós-S6 -----------------------------------------------------------

_INSERIR_SELO = (
    "INSERT INTO auditoria_selo (numero, id_inicio, id_fim, n_linhas, hash_bloco, hash_anterior,"
    " hash_encadeado, chave_id, versao_formato)"
    " SELECT coalesce(s.numero, 0) + 1, {inicio}, {fim}, {n}, sha256('x'),"
    " coalesce(s.hash_encadeado, decode(repeat('00', 32), 'hex')), sha256('y'), 'falso', 1"
    " FROM (SELECT 1) um LEFT JOIN LATERAL (SELECT * FROM auditoria_selo ORDER BY numero DESC"
    " LIMIT 1) s ON true"
)
_PRIMEIRA_POR_SELAR = (
    "(SELECT a.id FROM auditoria a WHERE a.id > coalesce(s.id_fim,"
    " '00000000-0000-0000-0000-000000000000') ORDER BY a.id LIMIT 1)"
)
_POR_SELAR = (
    "(SELECT count(*) FROM auditoria a WHERE a.id > coalesce(s.id_fim,"
    " '00000000-0000-0000-0000-000000000000'))"
)
_ULTIMA = "(SELECT max(id::text)::uuid FROM auditoria)"


@pytest.mark.parametrize(
    ("inicio", "fim", "n", "motivo"),
    [
        # O ataque da revisão (M2): um selo "seguinte" a acabar no fim do espaço dos UUID
        # parava a selagem para sempre.
        (_PRIMEIRA_POR_SELAR, "'ffffffff-ffff-7fff-bfff-ffffffffffff'", "1", "não existe"),
        (_PRIMEIRA_POR_SELAR, _ULTIMA, f"{_POR_SELAR} + 1", "linhas"),
        (f"{_ULTIMA}", _ULTIMA, "1", "primeira linha"),  # salta linhas por selar
    ],
    ids=["id_fim-inexistente", "n_linhas-errado", "salta-linhas"],
)
async def test_m2_selo_que_nao_corresponde_aos_dados_e_recusado(
    engine_isolado: AsyncEngine,
    sessoes: async_sessionmaker[AsyncSession],
    sessao: AsyncSession,
    inicio: str,
    fim: str,
    n: str,
    motivo: str,
) -> None:
    await _eventos(engine_isolado, 5)
    await _selar(sessoes)
    await _eventos(engine_isolado, 5)
    with pytest.raises(DBAPIError, match=motivo):
        async with engine_isolado.begin() as conn:
            await conn.execute(text(_INSERIR_SELO.format(inicio=inicio, fim=fim, n=n)))

    # A selagem continua e a cadeia fica íntegra.
    assert (await _selar(sessoes)).linhas == 5
    assert (await verificar(sessao, chave_do_selo())).ok


async def test_m3_ancora_deteta_selos_apagados_e_cadeia_refeita(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 30)
    await _selar(sessoes)
    estado = await estado_selagem(sessao)
    assert estado.ultimo_numero and estado.ultimo_hash and estado.linhas_por_selar == 0
    ancora = (estado.ultimo_numero, estado.ultimo_hash)

    assert (await verificar(sessao, chave_do_selo(), ancora=ancora)).ok
    errada = await verificar(sessao, chave_do_selo(), ancora=(ancora[0], "00" * 32))
    assert not errada.ok and "refeita" in (errada.motivo or "")

    # Root na VPS: apaga o último selo e as linhas dele. O que sobra continua coerente...
    async with engine_isolado.begin() as conn:
        for tabela in ("auditoria", "auditoria_selo"):
            await conn.execute(
                text(f"ALTER TABLE {tabela} DISABLE TRIGGER trg_{tabela}_so_acrescento")
            )
        await conn.execute(
            text(
                "DELETE FROM auditoria WHERE id > (SELECT id_fim FROM auditoria_selo"
                " WHERE numero = :n - 1)"
            ),
            {"n": ancora[0]},
        )
        await conn.execute(text("DELETE FROM auditoria_selo WHERE numero = :n"), {"n": ancora[0]})
        for tabela in ("auditoria", "auditoria_selo"):
            await conn.execute(
                text(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_so_acrescento")
            )
    assert (await verificar(sessao, chave_do_selo())).ok
    # ...mas não tem a âncora publicada fora da VPS.
    apagada = await verificar(sessao, chave_do_selo(), ancora=ancora)
    assert not apagada.ok and "não existe" in (apagada.motivo or "")


async def test_m3_publicar_ancora(
    engine_isolado: AsyncEngine, sessoes: async_sessionmaker[AsyncSession], sessao: AsyncSession
) -> None:
    await _eventos(engine_isolado, 3)
    await _selar(sessoes)
    estado = await estado_selagem(sessao)
    recebidos: list[tuple[dict[str, Any], str | None]] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        recebidos.append((json.loads(pedido.content), pedido.headers.get("authorization")))
        return httpx.Response(204)

    ok = await publicar_ancora(
        estado, "https://ancora.test/kixi", "segredo", httpx.MockTransport(responder)
    )
    assert ok
    [(corpo, autorizacao)] = recebidos
    assert corpo["numero"] == estado.ultimo_numero and corpo["hash"] == estado.ultimo_hash
    assert set(corpo) == {
        "origem",
        "versao_formato",
        "numero",
        "hash",
        "selado_em",
        "chave_id",
        "publicado_em",
    }  # nenhum dado da auditoria sai da VPS
    assert autorizacao == "Bearer segredo"

    falha = httpx.MockTransport(lambda _: httpx.Response(503))
    assert not await publicar_ancora(estado, "https://ancora.test/kixi", None, falha)


async def test_m2_metricas_e_ancora_no_worker(
    engine_isolado: AsyncEngine,
    sessoes: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from prometheus_client import REGISTRY

    from kixi.config import get_settings
    from kixi.workers import auditoria as worker

    publicadas: list[int | None] = []

    async def publicar(estado: Any, url: str, token: str | None) -> bool:
        publicadas.append(estado.ultimo_numero)
        return False  # falha: conta na métrica

    monkeypatch.setattr(worker.auditoria, "publicar_ancora", publicar)
    monkeypatch.setattr(
        worker,
        "get_settings",
        lambda: get_settings().model_copy(update={"ancora_auditoria_url": "https://a.test"}),
    )
    await _eventos(engine_isolado, 3)
    falhas_antes = REGISTRY.get_sample_value("kixi_auditoria_ancora_falhas_total") or 0

    meio_da_hora = datetime(2026, 12, 3, 10, 30, tzinfo=UTC)
    async with sessoes() as s:
        resultado = await worker.selar_e_ancorar(
            s, chave_do_selo(), agora=meio_da_hora, margem_segundos=0
        )
    assert resultado["selos"] >= 1 and resultado["ancora"] is False
    assert len(publicadas) == 1  # selos novos: publica
    assert REGISTRY.get_sample_value("kixi_auditoria_ancora_falhas_total") == falhas_antes + 1
    assert REGISTRY.get_sample_value("kixi_auditoria_linhas_por_selar") is not None
    assert (REGISTRY.get_sample_value("kixi_auditoria_ultimo_selo_timestamp_segundos") or 0) > 0

    async with sessoes() as s:  # sem selos novos, a meio da hora: não publica
        await worker.selar_e_ancorar(s, chave_do_selo(), agora=meio_da_hora, margem_segundos=0)
    async with sessoes() as s:  # sem selos novos, no início da hora: publica
        await worker.selar_e_ancorar(
            s, chave_do_selo(), agora=meio_da_hora.replace(minute=2), margem_segundos=0
        )
    assert len(publicadas) == 2
