"""Auditoria só de acrescento (RNF-12) e parâmetros versionados com quatro olhos (RF-BKO-03)."""

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from kixi.core.db import uuid7

pytestmark = pytest.mark.integration


# --- Auditoria ------------------------------------------------------------------------------


@pytest.fixture
async def registo_auditoria(engine: AsyncEngine) -> uuid.UUID:
    registo_id = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO auditoria (id, ator, acao, entidade, entidade_id, depois, ip) "
                "VALUES (:id, 'operador:teste', 'criar', 'kixikila', 'K-0001', "
                "CAST(:depois AS jsonb), '10.0.0.1')"
            ),
            {"id": registo_id, "depois": json.dumps({"estado": "rascunho"})},
        )
    return registo_id


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE auditoria SET acao = 'apagar-rasto' WHERE id = :id",
        "DELETE FROM auditoria WHERE id = :id",
        "TRUNCATE auditoria",
    ],
    ids=["update", "delete", "truncate"],
)
async def test_auditoria_recusa_alteracoes(
    engine: AsyncEngine, registo_auditoria: uuid.UUID, sql: str
) -> None:
    with pytest.raises(IntegrityError, match="só de acrescento"):
        async with engine.begin() as conn:
            await conn.execute(text(sql), {"id": registo_auditoria} if ":id" in sql else {})

    async with engine.connect() as conn:
        acao = await conn.scalar(
            text("SELECT acao FROM auditoria WHERE id = :id"), {"id": registo_auditoria}
        )
    assert acao == "criar"


# --- Parâmetros -----------------------------------------------------------------------------


async def _operador(conn: AsyncConnection) -> uuid.UUID:
    operador_id = uuid7()
    await conn.execute(
        text(
            "INSERT INTO operador (id, nome, email, papel, hash_palavra_passe, "
            "totp_segredo_cifrado, ativo) "
            "VALUES (:id, 'Operador de teste', :email, 'financeiro', 'x', '\\x00', true)"
        ),
        {"id": operador_id, "email": f"{operador_id}@kixi.test"},
    )
    return operador_id


@pytest.fixture
async def operadores(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    async with engine.begin() as conn:
        return await _operador(conn), await _operador(conn)


async def _propor(conn: AsyncConnection, proposto_por: uuid.UUID) -> uuid.UUID:
    parametro_id = uuid7()
    await conn.execute(
        text(
            "INSERT INTO parametro (id, chave, versao, valor, vigente_desde, proposto_por) "
            "VALUES (:id, :chave, 1, CAST(:valor AS jsonb), '2027-01-01', :por)"
        ),
        # A chave é única por teste; o valor de 1.000 Kz em cêntimos é o de
        # parametros/domain.py (a confirmar, secção 16).
        {
            "id": parametro_id,
            "chave": f"taxa_anual:{parametro_id}",
            "valor": "100000",
            "por": proposto_por,
        },
    )
    return parametro_id


async def _aprovar(conn: AsyncConnection, parametro_id: uuid.UUID, por: uuid.UUID) -> None:
    await conn.execute(
        text("UPDATE parametro SET aprovado_por = :por WHERE id = :id"),
        {"por": por, "id": parametro_id},
    )


async def test_quem_propoe_nao_aprova(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID]
) -> None:
    proponente, _ = operadores
    async with engine.begin() as conn:
        parametro_id = await _propor(conn, proponente)

    with pytest.raises(IntegrityError, match="ck_parametro_quatro_olhos"):
        async with engine.begin() as conn:
            await _aprovar(conn, parametro_id, proponente)


async def test_aprovacao_por_outro_operador_e_aceite(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID]
) -> None:
    proponente, aprovador = operadores
    async with engine.begin() as conn:
        parametro_id = await _propor(conn, proponente)
        await _aprovar(conn, parametro_id, aprovador)


async def test_proposta_pendente_pode_ser_retirada(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID]
) -> None:
    proponente, _ = operadores
    async with engine.begin() as conn:
        parametro_id = await _propor(conn, proponente)
        await conn.execute(text("DELETE FROM parametro WHERE id = :id"), {"id": parametro_id})


async def test_versao_nao_nasce_aprovada(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID]
) -> None:
    proponente, aprovador = operadores
    with pytest.raises(IntegrityError, match="nascer por aprovar"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO parametro (id, chave, versao, valor, vigente_desde, "
                    "proposto_por, aprovado_por) VALUES (:id, :chave, 1, CAST('1' AS jsonb), "
                    "'2027-01-01', :p, :a)"
                ),
                {"id": uuid7(), "chave": f"x:{uuid7()}", "p": proponente, "a": aprovador},
            )


@pytest.mark.parametrize(
    "sql",
    [
        # Ataque da revisão de segurança: o proponente troca-se por outro e aprova.
        "UPDATE parametro SET proposto_por = :outro, aprovado_por = :eu WHERE id = :id",
        # O aprovador muda o valor ao aprovar.
        "UPDATE parametro SET valor = CAST('999' AS jsonb), aprovado_por = :outro WHERE id = :id",
        # A proposta pendente é alterada sem ser aprovada.
        "UPDATE parametro SET valor = CAST('999' AS jsonb) WHERE id = :id",
    ],
    ids=["trocar-proponente", "aprovar-com-outro-valor", "editar-pendente"],
)
async def test_proposta_pendente_so_pode_ser_aprovada(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID], sql: str
) -> None:
    eu, outro = operadores
    async with engine.begin() as conn:
        parametro_id = await _propor(conn, eu)

    with pytest.raises(IntegrityError, match="só pode ser aprovada"):
        async with engine.begin() as conn:
            parametros = {"id": parametro_id, "eu": eu, "outro": outro}
            await conn.execute(text(sql), {k: v for k, v in parametros.items() if f":{k}" in sql})


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE parametro SET valor = CAST('1' AS jsonb) WHERE id = :id",
        "UPDATE parametro SET aprovado_por = NULL WHERE id = :id",
        "DELETE FROM parametro WHERE id = :id",
    ],
    ids=["mudar-valor", "desaprovar", "apagar"],
)
async def test_versao_aprovada_e_imutavel(
    engine: AsyncEngine, operadores: tuple[uuid.UUID, uuid.UUID], sql: str
) -> None:
    proponente, aprovador = operadores
    async with engine.begin() as conn:
        parametro_id = await _propor(conn, proponente)
        await _aprovar(conn, parametro_id, aprovador)

    with pytest.raises(IntegrityError, match="imutável"):
        async with engine.begin() as conn:
            await conn.execute(text(sql), {"id": parametro_id})


async def test_parametros_nao_se_truncam(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="só de acrescento"):
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE parametro"))
