"""Auditoria particionada por mês (RNF-12, migração 0012): partições à frente, DEFAULT de
segurança, triggers só de acrescento em todas as partições, permissões e migração dos dados."""

import asyncio
import logging
from datetime import UTC, date, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from kixi.core.db import SessaoKixi, uuid7
from kixi.modules.auditoria.domain import nome_particao
from kixi.modules.auditoria.service import garantir_particoes
from kixi.modules.parametros.domain import PARAMETROS_AUDITORIA_PADRAO, ParametrosAuditoria

pytestmark = pytest.mark.integration


def _mes(mais: int) -> date:
    hoje = datetime.now(UTC).date()
    total = hoje.year * 12 + hoje.month - 1 + mais
    return date(total // 12, total % 12 + 1, 1)


async def _particoes(engine: AsyncEngine) -> dict[str, str]:
    async with engine.connect() as conn:
        resultado = await conn.execute(
            text(
                "SELECT c.relname, pg_get_expr(c.relpartbound, c.oid) FROM pg_inherits i"
                " JOIN pg_class c ON c.oid = i.inhrelid"
                " WHERE i.inhparent = 'auditoria'::regclass"
            )
        )
        return dict(resultado.tuples().all())


async def test_auditoria_e_particionada_com_meses_a_frente_e_default(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        tipo = (
            await conn.execute(
                text("SELECT relkind::text FROM pg_class WHERE oid = 'auditoria'::regclass")
            )
        ).scalar_one()
    assert tipo == "p"
    particoes = await _particoes(engine)
    for mais in range(PARAMETROS_AUDITORIA_PADRAO.meses_particoes_futuras + 1):
        assert nome_particao(_mes(mais)) in particoes
    assert particoes["auditoria_padrao"] == "DEFAULT"
    assert particoes[nome_particao(_mes(0))].startswith("FOR VALUES FROM ('")


async def test_todas_as_particoes_sao_so_de_acrescento(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        em_falta = (
            await conn.execute(
                text(
                    """
                    SELECT c.relname, t.nome FROM pg_inherits i
                    JOIN pg_class c ON c.oid = i.inhrelid
                    CROSS JOIN (VALUES ('trg_auditoria_so_acrescento'),
                                       ('trg_auditoria_sem_truncate')) AS t(nome)
                    WHERE i.inhparent = 'auditoria'::regclass
                      AND NOT EXISTS (SELECT 1 FROM pg_trigger g
                                      WHERE g.tgrelid = c.oid AND g.tgname = t.nome
                                        AND g.tgenabled = 'A')
                    """
                )
            )
        ).all()
    assert em_falta == []
    particao = nome_particao(_mes(0))
    for sql in (
        f"TRUNCATE {particao}",
        f"UPDATE {particao} SET acao = 'x'",  # noqa: S608 (nome fixo, nome_particao)
        f"DELETE FROM {particao}",  # noqa: S608
        "UPDATE auditoria SET acao = 'x'",
    ):
        with pytest.raises(DBAPIError, match="só de acrescento"):
            async with engine.begin() as conn:
                await conn.execute(text("SET LOCAL session_replication_role = replica"))
                await conn.execute(text(sql))


async def test_garantir_particoes_e_idempotente_e_as_novas_herdam_tudo(
    engine_isolado: AsyncEngine,
) -> None:
    sessoes = async_sessionmaker(engine_isolado, sync_session_class=SessaoKixi)
    async with sessoes() as s:
        assert (await garantir_particoes(s)).criadas == 0  # a migração já as criou
    async with sessoes() as s:
        resultado = await garantir_particoes(s, ParametrosAuditoria(meses_particoes_futuras=6))
    assert resultado.criadas == 3
    assert resultado.linhas_na_padrao == 0
    particoes = await _particoes(engine_isolado)
    nova = nome_particao(_mes(6))
    assert nova in particoes

    async with engine_isolado.connect() as conn:
        gatilhos = (
            (
                await conn.execute(
                    text(
                        "SELECT tgname FROM pg_trigger WHERE tgrelid = CAST(:t AS regclass)"
                        " AND tgenabled = 'A' ORDER BY 1"
                    ),
                    {"t": nova},
                )
            )
            .scalars()
            .all()
        )
        dono = (
            await conn.execute(
                text(
                    "SELECT c.relowner = p.relowner AND NOT EXISTS ("
                    " SELECT 1 FROM aclexplode(c.relacl) a"
                    " WHERE a.grantee <> c.relowner)"
                    " FROM pg_class c, pg_class p WHERE c.oid = CAST(:t AS regclass)"
                    " AND p.oid = 'auditoria'::regclass"
                ),
                {"t": nova},
            )
        ).scalar_one()
    assert gatilhos == ["trg_auditoria_sem_truncate", "trg_auditoria_so_acrescento"]
    assert dono  # do dono da auditoria e sem privilégios para ninguém

    with pytest.raises(DBAPIError, match=r"0\.\.24"):
        async with sessoes() as s:
            await garantir_particoes(s, ParametrosAuditoria(meses_particoes_futuras=25))


async def test_linha_fora_das_particoes_vai_para_a_default_e_alerta(
    engine_isolado: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    async with engine_isolado.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO auditoria (id, ator, acao, entidade, entidade_id, em)"
                " VALUES (:id, 'bd:teste', 'criar', 'teste', 'x', '2099-01-01T00:00:00Z')"
            ),
            {"id": uuid7()},
        )
    sessoes = async_sessionmaker(engine_isolado, sync_session_class=SessaoKixi)
    with caplog.at_level(logging.CRITICAL, logger="kixi.auditoria"):
        async with sessoes() as s:
            resultado = await garantir_particoes(s)
    assert resultado.linhas_na_padrao == 1
    assert "DEFAULT tem 1 linhas" in caplog.text


async def test_papel_da_app_so_le_pelo_pai_e_garante_particoes(
    engine_isolado: AsyncEngine,
) -> None:
    """Como o permissoes.sql: SELECT na auditoria e EXECUTE nas duas funções; nada nas
    partições (as futuras também nascem sem privilégios)."""
    async with engine_isolado.begin() as conn:
        await conn.execute(
            text(
                "DO $$ BEGIN CREATE ROLE kixi_teste_app NOLOGIN;"
                " EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
        await conn.execute(text("GRANT SELECT ON auditoria TO kixi_teste_app"))
        await conn.execute(text("GRANT SELECT ON auditoria_selo TO kixi_teste_app"))
        await conn.execute(
            text(
                "GRANT EXECUTE ON FUNCTION kixi_auditoria_garantir_particoes(integer),"
                " kixi_auditoria_linhas_na_padrao() TO kixi_teste_app"
            )
        )
    async with engine_isolado.begin() as conn:
        await conn.execute(text("SET LOCAL ROLE kixi_teste_app"))
        await conn.execute(text("SELECT count(*) FROM auditoria"))
        assert (
            await conn.execute(text("SELECT kixi_auditoria_garantir_particoes(8)"))
        ).scalar_one() == 5  # meses 4 a 8
        assert (
            await conn.execute(text("SELECT kixi_auditoria_linhas_na_padrao()"))
        ).scalar_one() == 0
    for sql in (
        f"SELECT count(*) FROM {nome_particao(_mes(0))}",  # noqa: S608
        # Criada pela app (pela função), nasce sem privilégios.
        f"SELECT count(*) FROM {nome_particao(_mes(8))}",  # noqa: S608
        "SELECT count(*) FROM auditoria_padrao",
        "INSERT INTO auditoria (id, ator, acao, entidade, entidade_id) VALUES"
        " (gen_random_uuid(), 'x', 'x', 'x', 'x')",
        f"ALTER TABLE auditoria DETACH PARTITION {nome_particao(_mes(0))}",
        "SELECT kixi_auditoria_particao(current_date)",
        "UPDATE auditoria_selo SET n_linhas = 1",
        "DELETE FROM auditoria_selo",
        # M2 (revisão pós-S6): a app só lê os selos; só o kixi_selador sela.
        "INSERT INTO auditoria_selo (numero) VALUES (NULL)",
        "SELECT kixi_auditoria_transacoes_abertas()",
    ):
        with pytest.raises(DBAPIError, match=r"permission denied|must be owner"):
            async with engine_isolado.begin() as conn:
                await conn.execute(text("SET LOCAL ROLE kixi_teste_app"))
                await conn.execute(text(sql))


def test_migracao_preserva_dados_e_grants(
    url_bd: str, url_modelo: str, alembic_cfg: Config
) -> None:
    """0011 → 0012 numa BD com linhas: as mesmas linhas (e ids), os GRANTs e os triggers."""
    nome = f"kixi_m{uuid7().hex[-12:]}"
    url = make_url(url_bd).set(database=nome).render_as_string(hide_password=False)

    async def preparar() -> None:
        admin = create_async_engine(url_bd, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{nome}" TEMPLATE kixi_modelo'))
            await conn.execute(
                text(
                    "DO $$ BEGIN CREATE ROLE kixi_teste_leitor NOLOGIN;"
                    " EXCEPTION WHEN duplicate_object THEN NULL; END $$"
                )
            )
        await admin.dispose()

    async def consultar(sql: str) -> list[tuple[object, ...]]:
        eng = create_async_engine(url, poolclass=NullPool)
        try:
            async with eng.begin() as conn:
                resultado = await conn.execute(text(sql))
                return [tuple(r) for r in resultado] if resultado.returns_rows else []
        finally:
            await eng.dispose()

    asyncio.run(preparar())
    cfg = Config(alembic_cfg.config_file_name)
    cfg.set_main_option("script_location", alembic_cfg.get_main_option("script_location") or "")
    cfg.set_main_option("sqlalchemy.url", url)
    command.downgrade(cfg, "0011")
    asyncio.run(
        consultar(
            "SELECT kixi_registar_evento('job:teste', 'antes_da_0012', 'teste', g::text,"
            " jsonb_build_object('g', g), NULL, NULL) FROM generate_series(1, 500) g"
        )
    )
    asyncio.run(consultar("GRANT SELECT ON auditoria TO kixi_teste_leitor"))
    antes = asyncio.run(
        consultar("SELECT id, ator, acao, depois::text, em FROM auditoria ORDER BY id")
    )

    command.upgrade(cfg, "head")
    depois = asyncio.run(
        consultar("SELECT id, ator, acao, depois::text, em FROM auditoria ORDER BY id")
    )
    assert depois == antes
    [(particionada, leitor)] = asyncio.run(
        consultar(
            "SELECT relkind = 'p', has_table_privilege('kixi_teste_leitor', 'auditoria', 'SELECT')"
            " FROM pg_class WHERE oid = 'auditoria'::regclass"
        )
    )
    assert particionada and leitor
    with pytest.raises(DBAPIError, match="só de acrescento"):
        asyncio.run(consultar("DELETE FROM auditoria"))
