"""Auditoria transversal (RF-BKO-06, RNF-12, RNF-13): quem, o quê, quando, de onde, antes
e depois de cada escrita, na mesma transação e sem dados pessoais.

A secção 14 dos requisitos não tem TC para RF-BKO-06; estes testes cobrem-no até a equipa
atribuir um id.
"""

import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi, uuid7
from kixi.modules.auditoria.service import com_acao, registar_evento
from kixi.modules.identidade.models import Utilizador
from kixi.modules.onboarding.models import Banco

pytestmark = pytest.mark.integration

OMITIDO = "[omitido]"


@pytest.fixture
def sessoes(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)


async def _registos(engine: AsyncEngine, entidade_id: uuid.UUID | str) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        resultado = await conn.execute(
            text(
                "SELECT id, ator, acao, entidade, antes, depois, host(ip) AS ip, id_correlacao,"
                " depois::text AS depois_txt FROM auditoria WHERE entidade_id = :id"
            ),
            {"id": str(entidade_id)},
        )
        return [dict(linha._mapping) for linha in resultado]


def _banco() -> Banco:
    codigo = uuid7().hex[-8:]
    return Banco(codigo=codigo, nome=f"Banco {codigo}", dia_processamento_salarios=25)


# --- quem, o quê, quando, de onde ----------------------------------------------------------


async def test_escrita_regista_ator_acao_ip_e_correlacao(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    banco = _banco()
    with em_contexto("kixi_operador:op-1", "10.1.2.3", "pedido-0001"):
        async with sessoes() as s, s.begin():
            s.add(banco)

    [registo] = await _registos(engine, banco.id)
    assert registo["ator"] == "kixi_operador:op-1"
    assert registo["acao"] == "criar"
    assert registo["entidade"] == "banco"
    assert registo["ip"] == "10.1.2.3"
    assert registo["id_correlacao"] == "pedido-0001"
    assert registo["antes"] is None
    assert registo["depois"]["codigo"] == banco.codigo
    assert registo["id"].version == 7


async def test_alteracao_guarda_so_os_campos_que_mudaram(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    banco = _banco()
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s, s.begin():
            s.add(banco)
        async with sessoes() as s, s.begin():
            guardado = await s.get(Banco, banco.id)
            assert guardado is not None
            guardado.nome = "Nome novo"

    [alteracao] = [r for r in await _registos(engine, banco.id) if r["acao"] == "alterar"]
    assert alteracao["antes"]["nome"] == banco.nome
    assert alteracao["depois"]["nome"] == "Nome novo"
    assert "codigo" not in alteracao["antes"]
    assert "codigo" not in alteracao["depois"]


async def test_apagar_guarda_a_linha_como_estava(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    banco = _banco()
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s, s.begin():
            s.add(banco)
        async with sessoes() as s, s.begin():
            await s.delete(await s.get(Banco, banco.id))

    [apagar] = [r for r in await _registos(engine, banco.id) if r["acao"] == "apagar"]
    assert apagar["antes"]["codigo"] == banco.codigo
    assert apagar["depois"] is None


async def test_escrita_desfeita_nao_deixa_auditoria(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    banco = _banco()
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s:
            s.add(banco)
            await s.flush()  # o INSERT e o registo de auditoria chegam à BD...
            await s.rollback()  # ...e desaparecem juntos

    assert await _registos(engine, banco.id) == []


async def test_sem_contexto_o_ator_e_o_papel_de_bd(engine: AsyncEngine) -> None:
    # Ex.: alguém com acesso direto à BD (psql). Fica registado na mesma.
    banco_id = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :codigo, 'Direto', 25, false, true)"
            ),
            {"id": banco_id, "codigo": banco_id.hex[-8:]},
        )

    [registo] = await _registos(engine, banco_id)
    assert registo["ator"].startswith("bd:")
    assert registo["ip"] is None


async def test_com_acao_da_nome_de_negocio_as_escritas(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    dentro, fora = _banco(), _banco()
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s, s.begin():
            async with com_acao(s, "registar_banco_piloto"):
                s.add(dentro)
            s.add(fora)

    assert [r["acao"] for r in await _registos(engine, dentro.id)] == ["registar_banco_piloto"]
    assert [r["acao"] for r in await _registos(engine, fora.id)] == ["criar"]


# --- RNF-13: nenhum dado pessoal em claro --------------------------------------------------


def _utilizador() -> Utilizador:
    agora = datetime.now(UTC)
    sufixo = uuid7().hex[-9:]
    return Utilizador(
        nome_completo="Maria Teresa dos Santos",
        bi_cifrado=b"BI-CIFRADO-000123456LA042",
        bi_hash=f"hashdobi{sufixo}",
        nif_cifrado=b"NIF-CIFRADO-5417000000",
        telefone=f"9{sufixo[:8]}",
        email=f"maria.{sufixo}@exemplo.ao",
        hash_palavra_passe="$argon2id$v=19$segredo",
        totp_segredo_cifrado=b"TOTP-SEGREDO",
        data_nascimento=date(1990, 5, 17),
        termos_versao="1.0",
        termos_aceites_em=agora,
        consentimento_partilha_banco_em=agora,
        consentimento_debito_em=agora,
    )


async def test_dados_pessoais_e_segredos_nunca_ficam_em_claro(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    utilizador = _utilizador()
    with em_contexto("anonimo", "10.0.0.9"):
        async with sessoes() as s, s.begin():
            s.add(utilizador)

    [registo] = await _registos(engine, utilizador.id)
    depois, texto = registo["depois"], registo["depois_txt"]
    for campo in (
        "nome_completo",
        "bi_cifrado",
        "bi_hash",
        "nif_cifrado",
        "telefone",
        "email",
        "hash_palavra_passe",
        "totp_segredo_cifrado",
    ):
        assert depois[campo] == OMITIDO, campo
    for valor in (
        utilizador.nome_completo,
        utilizador.bi_hash,
        utilizador.telefone,
        utilizador.email,
        "argon2id",
        b"BI-CIFRADO".hex(),
        "Maria",
    ):
        assert valor not in texto, valor
    assert depois["estado"] == "pendente"  # o que não é pessoal continua visível


async def test_alterar_dado_pessoal_mostra_que_mudou_sem_o_valor(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    utilizador = _utilizador()
    with em_contexto("participante:u-1"):
        async with sessoes() as s, s.begin():
            s.add(utilizador)
        async with sessoes() as s, s.begin():
            guardado = await s.get(Utilizador, utilizador.id)
            assert guardado is not None
            guardado.telefone = "923000111"

    [alteracao] = [r for r in await _registos(engine, utilizador.id) if r["acao"] == "alterar"]
    assert alteracao["antes"]["telefone"] == OMITIDO
    assert alteracao["depois"]["telefone"] == OMITIDO
    assert "923000111" not in alteracao["depois_txt"]


async def test_registar_evento_sem_escrita_e_filtra_dados_pessoais(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    # Mockup B04: "Este acesso fica registado na auditoria".
    cliente = str(uuid7())
    with em_contexto("banco_analista:a-7", "10.2.0.4", "pedido-0002"):
        async with sessoes() as s, s.begin():
            await registar_evento(
                s,
                "consultar_dados_completos",
                "utilizador",
                cliente,
                {"motivo": "validação salarial", "telefone": "923456789", "nif": "5417000000"},
            )

    [registo] = await _registos(engine, cliente)
    assert registo["acao"] == "consultar_dados_completos"
    assert registo["ator"] == "banco_analista:a-7"
    assert registo["ip"] == "10.2.0.4"
    assert registo["depois"] == {
        "motivo": "validação salarial",
        "telefone": OMITIDO,
        "nif": OMITIDO,
    }


# --- RNF-12: 100% das escritas --------------------------------------------------------------


async def test_todas_as_tabelas_tem_trigger_de_auditoria_ativo(engine: AsyncEngine) -> None:
    # Falha quando uma migração nova cria uma tabela e se esquece dos triggers, ou quando
    # alguém os desativa ou troca a função.
    async with engine.connect() as conn:
        resultado = await conn.execute(
            text(
                """
                SELECT c.relname, sufixo FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                CROSS JOIN (VALUES ('_auditoria'), ('_auditoria_truncate')) AS s(sufixo)
                WHERE n.nspname = 'public' AND c.relkind = 'r'
                  -- A auditoria (e as suas partições, 0012) e os selos dela são a própria
                  -- auditoria: auditá-los criaria linhas novas por selar a cada selagem.
                  AND c.relname NOT IN ('auditoria', 'auditoria_selo', 'alembic_version')
                  AND NOT (c.relispartition
                           AND pg_partition_root(c.oid) = 'auditoria'::regclass)
                  AND NOT EXISTS (
                      SELECT 1 FROM pg_trigger t
                      WHERE t.tgrelid = c.oid AND t.tgname = 'trg_' || c.relname || sufixo
                        AND t.tgenabled = 'A'  -- ENABLE ALWAYS
                        AND t.tgfoid = 'kixi_auditar'::regproc)
                """
            )
        )
        em_falta = resultado.all()
    assert em_falta == []


async def test_triggers_de_imutabilidade_disparam_sempre(engine: AsyncEngine) -> None:
    # Com ENABLE ALWAYS, `SET session_replication_role = replica` não os desliga.
    async with engine.connect() as conn:
        resultado = await conn.execute(
            text(
                "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal"
                " AND tgname LIKE 'trg\\_%' AND tgenabled <> 'A'"
            )
        )
        assert resultado.scalars().all() == []

    with pytest.raises(DBAPIError, match="só de acrescento"):
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL session_replication_role = replica"))
            await conn.execute(text("DELETE FROM auditoria"))


# --- Revisão de segurança S0, passo 2 ------------------------------------------------------


async def test_papel_sem_permissao_nao_forja_registos(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DO $$ BEGIN CREATE ROLE kixi_teste_sem_privilegios NOLOGIN;"
                " EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL ROLE kixi_teste_sem_privilegios"))
            await conn.execute(
                text(
                    "SELECT kixi_registar_evento('kixi_compliance:falso', 'aprovar_lote',"
                    " 'lote', 'x', NULL, NULL, NULL)"
                )
            )


async def test_tabela_temporaria_nao_escreve_auditoria_falsa(engine: AsyncEngine) -> None:
    with pytest.raises(DBAPIError, match="esquema public"):
        async with engine.begin() as conn:
            await conn.execute(
                text("CREATE TEMP TABLE lancamento (id uuid, valor bigint) ON COMMIT DROP")
            )
            await conn.execute(
                text(
                    "CREATE TRIGGER falso AFTER INSERT ON pg_temp.lancamento"
                    " FOR EACH ROW EXECUTE FUNCTION kixi_auditar()"
                )
            )
            await conn.execute(
                text("INSERT INTO pg_temp.lancamento VALUES (:id, 1)"), {"id": uuid7()}
            )


async def test_acao_nao_fica_presa_depois_de_uma_excecao(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    depois = _banco()
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s, s.begin():
            with pytest.raises(ValueError, match="validação"):
                async with com_acao(s, "aprovar_parametro"):
                    raise ValueError("validação falhou")
            s.add(depois)  # o chamador apanhou o erro e continuou

    assert [r["acao"] for r in await _registos(engine, depois.id)] == ["criar"]


async def test_filtro_apanha_chaves_aninhadas_maiusculas_e_variantes(
    engine: AsyncEngine, sessoes: async_sessionmaker[AsyncSession]
) -> None:
    evento = str(uuid7())
    detalhe = {
        "motivo": "revisão",
        "cliente": {"BI": "000123456LA042", "Email": "a@b.ao", "nome": "Ana"},
        "contas": [{"iban_destino": "AO06...", "banco": "BAI"}],
        "nif_cliente": "5417000000",
        "data_nascimento": "1990-01-01",
        "telemovel": "923000000",
        "Morada": "Rua 1",
    }
    with em_contexto("kixi_operador:op-1"):
        async with sessoes() as s, s.begin():
            await registar_evento(s, "rever_cliente", "utilizador", evento, detalhe)

    [registo] = await _registos(engine, evento)
    assert registo["depois"] == {
        "motivo": "revisão",
        "cliente": {"BI": OMITIDO, "Email": OMITIDO, "nome": OMITIDO},
        "contas": [{"iban_destino": OMITIDO, "banco": "BAI"}],
        "nif_cliente": OMITIDO,
        "data_nascimento": OMITIDO,
        "telemovel": OMITIDO,
        "Morada": OMITIDO,
    }


# Cada coluna das tabelas com dados pessoais tem de estar classificada. Uma coluna nova
# faz este teste falhar até alguém decidir se é pessoal (e, se for, se o filtro a apanha).
CLASSIFICACAO: dict[str, dict[str, bool]] = {  # coluna -> é pessoal?
    "utilizador": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "estado": False,
        "tentativas_falhadas": False,
        "termos_versao": False,
        "telefone_verificado_em": False,
        "email_verificado_em": False,
        "bloqueado_ate": False,
        "termos_aceites_em": False,
        "consentimento_partilha_banco_em": False,
        "consentimento_debito_em": False,
        "data_nascimento": True,
        "nome_completo": True,
        "bi_cifrado": True,
        "bi_hash": True,
        "nif_cifrado": True,
        "telefone": True,
        "email": True,
        "hash_palavra_passe": True,
        "totp_segredo_cifrado": True,
    },
    "conta_bancaria": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "utilizador_id": False,
        "banco_id": False,
        "principal": False,
        "numero_cifrado": True,
        "numero_hash": True,
    },
    "operador": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "papel": False,
        "banco_id": False,
        "ativo": False,
        "nome": True,
        "email": True,
        "hash_palavra_passe": True,
        "totp_segredo_cifrado": True,
        "tentativas_falhadas": False,
        "bloqueado_ate": False,
        "ativado_em": False,
    },
    # RF-BKO-07: o convite guarda só o hash do token (pessoal: omitido).
    "convite_operador": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "operador_id": False,
        "token_hash": True,
        "expira_em": False,
        "usado_em": False,
        "anulado_em": False,
        "tentativas_falhadas": False,
    },
    # RF-BKO-07/03: o nome e o e-mail do operador proposto vão em `dados`; o filtro tira-os
    # lá de dentro (test_administracao_api), o resto da proposta fica auditado.
    "proposta_admin": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "tipo": False,
        "alvo_id": False,
        "dados": False,
        "motivo": False,
        "estado": False,
        "proposto_por": False,
        "decidido_por": False,
        "decidido_em": False,
        "nota_decisao": False,
    },
    # M1 (revisão S5): a auditoria da notificação guarda só ids, evento, canal e estado; os
    # parâmetros (valores, datas, conta) ficam omitidos, para a retenção apagar de facto.
    "notificacao": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "utilizador_id": False,
        "operador_id": False,
        "destinatario": False,
        "canal": False,
        "evento": False,
        "referencia": False,
        "categoria": False,
        "obrigatoria": False,
        "parametros": True,
        "estado": False,
        "tentativas": False,
        "proxima_tentativa_em": False,
        "enviada_em": False,
        "erro": False,
        "lida_em": False,
    },
    "dispositivo": {
        "id": False,
        "criado_em": False,
        "atualizado_em": False,
        "utilizador_id": False,
        "plataforma": False,
        "token_cifrado": True,
        "token_hash": True,
        "sessao_familia_id": False,
    },
}


@pytest.mark.parametrize("tabela", sorted(CLASSIFICACAO))
async def test_colunas_pessoais_classificadas_e_omitidas(engine: AsyncEngine, tabela: str) -> None:
    async with engine.connect() as conn:
        colunas = (
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_schema = 'public' AND table_name = :t"
                    ),
                    {"t": tabela},
                )
            )
            .scalars()
            .all()
        )
        assert set(colunas) == set(CLASSIFICACAO[tabela]), "classificar as colunas novas"

        # Os argumentos do trigger e as colunas bytea, como o kixi_auditar os calcula.
        argumentos: bytes = await conn.scalar(
            text("SELECT tgargs FROM pg_trigger WHERE tgname = :n"),
            {"n": f"trg_{tabela}_auditoria"},
        )
        extra = [a.decode() for a in argumentos.split(b"\x00") if a]
        bytea = (
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = :t"
                        " AND table_schema = 'public' AND data_type = 'bytea'"
                    ),
                    {"t": tabela},
                )
            )
            .scalars()
            .all()
        )
        omitido = await conn.scalar(
            text("SELECT kixi_auditoria_omitir(CAST(:dados AS jsonb), CAST(:extra AS text[]))"),
            {
                "dados": json.dumps({coluna: "valor" for coluna in colunas}),
                "extra": [*extra, *bytea],
            },
        )

    for coluna, pessoal in CLASSIFICACAO[tabela].items():
        assert (omitido[coluna] == OMITIDO) is pessoal, coluna


async def test_lancamentos_do_razao_sao_auditados(engine: AsyncEngine) -> None:
    transacao_id = uuid7()
    with em_contexto("job:liquidacao"):
        async with async_sessionmaker(engine, sync_session_class=SessaoKixi)() as s, s.begin():
            contas = (
                (
                    await s.execute(
                        text(
                            "SELECT id FROM conta_razao"
                            " WHERE codigo IN ('flg_custodia', 'operacional_kixi')"
                        )
                    )
                )
                .scalars()
                .all()
            )
            await s.execute(
                text(
                    "INSERT INTO transacao_razao (id, tipo, referencia, chave_idempotencia)"
                    " VALUES (:id, 'teste', 'auditoria', :chave)"
                ),
                {"id": transacao_id, "chave": f"auditoria:{transacao_id}"},
            )
            for conta, valor in zip(contas, (2_500, -2_500), strict=True):
                await s.execute(
                    text(
                        "INSERT INTO lancamento (id, transacao_id, conta_id, valor)"
                        " VALUES (:id, :t, :c, :v)"
                    ),
                    {"id": uuid7(), "t": transacao_id, "c": conta, "v": valor},
                )

    async with engine.connect() as conn:
        registos = (
            await conn.execute(
                text(
                    "SELECT entidade, ator FROM auditoria WHERE entidade_id = :t"
                    " OR depois ->> 'transacao_id' = :t"
                ),
                {"t": str(transacao_id)},
            )
        ).all()
    assert sorted(registos) == [
        ("lancamento", "job:liquidacao"),
        ("lancamento", "job:liquidacao"),
        ("transacao_razao", "job:liquidacao"),
    ]
