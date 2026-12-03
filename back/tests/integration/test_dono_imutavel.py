"""Migração 0015 (revisão de segurança pós-S6, B9): o dono de uma conta bancária ou de um
dispositivo não muda. O AAD prende o cifrado à linha; isto prende a linha ao dono."""

import secrets
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from apoio import criar_banco
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.cifra import cifrar, hash_pesquisa
from kixi.core.db import uuid7

pytestmark = pytest.mark.integration


async def _pessoa(engine: AsyncEngine, banco: uuid.UUID) -> dict[str, Any]:
    agora = datetime.now(UTC)
    u, c, d = uuid7(), uuid7(), uuid7()
    sufixo = f"{secrets.randbelow(10**8):08d}"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO utilizador (id, nome_completo, data_nascimento, bi_cifrado, bi_hash,"
                " nif_cifrado, telefone, email, hash_palavra_passe, estado, tentativas_falhadas,"
                " termos_versao, termos_aceites_em, consentimento_partilha_banco_em,"
                " consentimento_debito_em) VALUES (:id, 'P', :nasc, :bi, :bh, :nif, :tel,"
                " :email, 'x', 'ativo', 0, '1.0', :agora, :agora, :agora)"
            ),
            {
                "id": u,
                "nasc": date(1990, 1, 1),
                "bi": cifrar(f"0{sufixo}LA042", "utilizador.bi", id_linha=u),
                "bh": hash_pesquisa(f"0{sufixo}LA042", "bi"),
                "nif": cifrar(f"54{sufixo}", "utilizador.nif", id_linha=u),
                "tel": f"+2449{sufixo}",
                "email": f"d{sufixo}@exemplo.ao",
                "agora": agora,
            },
        )
        await conn.execute(
            text(
                "INSERT INTO conta_bancaria (id, utilizador_id, banco_id, numero_cifrado,"
                " numero_hash, principal) VALUES (:id, :u, :b, :n, :h, true)"
            ),
            {
                "id": c,
                "u": u,
                "b": banco,
                "n": cifrar(f"0040{sufixo}0017", "conta_bancaria.numero", id_linha=c),
                "h": hash_pesquisa(f"0040{sufixo}0017", "conta"),
            },
        )
        token = "fcm-" + secrets.token_hex(16)
        await conn.execute(
            text(
                "INSERT INTO dispositivo (id, utilizador_id, plataforma, token_cifrado,"
                " token_hash) VALUES (:id, :u, 'android', :t, :h)"
            ),
            {
                "id": d,
                "u": u,
                "t": cifrar(token, "dispositivo.token", id_linha=d),
                "h": hash_pesquisa(token, "dispositivo.token"),
            },
        )
    return {"utilizador": u, "conta": c, "dispositivo": d}


async def _update(engine: AsyncEngine, sql: str, **parametros: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), parametros)


@pytest.mark.parametrize(
    ("tabela", "chave", "atribuicao"),
    [
        ("conta_bancaria", "conta", "utilizador_id = :outro_utilizador"),
        ("conta_bancaria", "conta", "banco_id = :outro_banco"),
        ("conta_bancaria", "conta", "numero_hash = repeat('0', 64)"),
        ("conta_bancaria", "conta", "id = :novo_id"),
        ("dispositivo", "dispositivo", "utilizador_id = :outro_utilizador"),
        ("dispositivo", "dispositivo", "token_hash = repeat('0', 64)"),
        ("dispositivo", "dispositivo", "id = :novo_id"),
    ],
)
async def test_dono_e_identificador_sao_imutaveis(
    engine: AsyncEngine, tabela: str, chave: str, atribuicao: str
) -> None:
    banco, outro_banco = await criar_banco(engine), await criar_banco(engine)
    a = await _pessoa(engine, banco["id"])
    b = await _pessoa(engine, banco["id"])
    parametros = {
        "id": a[chave],
        "outro_utilizador": b["utilizador"],
        "outro_banco": outro_banco["id"],
        "novo_id": uuid7(),
    }
    usados = {k: v for k, v in parametros.items() if f":{k}" in f"{atribuicao} :id"}
    with pytest.raises(IntegrityError, match="imutáveis"):
        await _update(
            engine,
            f"UPDATE {tabela} SET {atribuicao} WHERE id = :id",  # noqa: S608
            **usados,
        )


async def test_fluxos_legitimos_continuam(engine: AsyncEngine) -> None:
    banco = await criar_banco(engine)
    a = await _pessoa(engine, banco["id"])
    # Conta principal, recifragem do número e sessão do dispositivo mudam; apagar também.
    await _update(
        engine, "UPDATE conta_bancaria SET principal = false WHERE id = :id", id=a["conta"]
    )
    await _update(
        engine,
        "UPDATE conta_bancaria SET numero_cifrado = :n WHERE id = :id",
        n=cifrar("00400000000017", "conta_bancaria.numero", id_linha=a["conta"]),
        id=a["conta"],
    )
    await _update(
        engine,
        "UPDATE dispositivo SET sessao_familia_id = :s WHERE id = :id",
        s=uuid7(),
        id=a["dispositivo"],
    )
    await _update(engine, "DELETE FROM dispositivo WHERE id = :id", id=a["dispositivo"])
    await _update(engine, "DELETE FROM conta_bancaria WHERE id = :id", id=a["conta"])


async def test_triggers_enable_always(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        estados = dict(
            (
                await conn.execute(
                    text(
                        "SELECT tgname::text, tgenabled::text FROM pg_trigger WHERE tgname IN"
                        " ('trg_conta_bancaria_dono', 'trg_dispositivo_dono')"
                    )
                )
            ).all()
        )
    assert estados == {"trg_conta_bancaria_dono": "A", "trg_dispositivo_dono": "A"}
