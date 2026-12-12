"""`python -m kixi.cli recifrar-campos` (RNF-07): cifrados presos à linha (AAD com o id).

Cria uma linha em cada coluna cifrada, põe-nas no formato antigo (AAD só com o campo, como
até ao pós-S6), recifra e confirma: formato atual, decifra com o id da própria linha e não
com o de outra, idempotente, auditado sem valores, e o trigger do sorteio continua ativo.
"""

import argparse
import secrets
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from apoio import criar_banco, kixikila_nova, operador, sessoes
from cryptography.exceptions import InvalidTag
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from kixi import cli
from kixi.core import cifra, recifragem
from kixi.core.cifra import cifrar, decifrar, hash_pesquisa
from kixi.core.contexto import em_contexto
from kixi.core.db import uuid7
from kixi.core.recifragem import RecifragemRecusada, recifrar_campo
from kixi.core.security import Papel
from kixi.modules.auditoria.service import registar_evento
from kixi.modules.mercado import service as mercado
from kixi.modules.mercado.service import DadosKixikila, NivelMercado
from kixi.modules.notificacoes import service as notificacoes

pytestmark = pytest.mark.integration

CAMPOS = {(c.tabela, c.coluna): c for c in cli.CAMPOS_CIFRADOS}


def _legado(valor: str, campo: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return bytes([1]) + nonce + cifra._aes(1).encrypt(nonce, valor.encode(), campo.encode())


async def _utilizador(engine: AsyncEngine, banco: uuid.UUID) -> dict[str, Any]:
    agora = datetime.now(UTC)
    u, c = uuid7(), uuid7()
    sufixo = f"{secrets.randbelow(10**8):08d}"
    valores = {
        "bi": f"0{sufixo}LA042",
        "nif": f"54{sufixo}",
        "totp": "JBSWY3DPEHPK3PXP",
        "conta": f"0040{sufixo}00017",
    }
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO utilizador (id, nome_completo, data_nascimento, bi_cifrado, bi_hash,"
                " nif_cifrado, telefone, email, hash_palavra_passe, totp_segredo_cifrado, estado,"
                " tentativas_falhadas, termos_versao, termos_aceites_em,"
                " consentimento_partilha_banco_em, consentimento_debito_em) VALUES (:id, 'P',"
                " :nasc, :bi, :bi_hash, :nif, :tel, :email, 'x', :totp, 'ativo', 0, '1.0',"
                " :agora, :agora, :agora)"
            ),
            {
                "id": u,
                "nasc": date(1990, 1, 1),
                "bi": cifrar(valores["bi"], "utilizador.bi", id_linha=u),
                "bi_hash": hash_pesquisa(valores["bi"], "bi"),
                "nif": cifrar(valores["nif"], "utilizador.nif", id_linha=u),
                "tel": f"+2449{sufixo}",
                "email": f"r{sufixo}@exemplo.ao",
                "totp": cifrar(valores["totp"], "utilizador.totp", id_linha=u),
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
                "n": cifrar(valores["conta"], "conta_bancaria.numero", id_linha=c),
                "h": hash_pesquisa(valores["conta"], "conta"),
            },
        )
    return {"id": u, "conta_id": c, **valores}


async def _cenario(engine: AsyncEngine) -> dict[tuple[str, str], tuple[uuid.UUID, str]]:
    """Uma linha por coluna cifrada, já no formato atual: (tabela, coluna) -> (id, valor)."""
    banco = await criar_banco(engine)
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    p = await _utilizador(engine, banco["id"])
    dados = kixikila_nova(banco["id"])
    with em_contexto("job:teste"):
        async with sessoes(engine)() as s:
            k = await mercado.criar(
                s,
                uuid.UUID(criador["id"]),
                DadosKixikila(
                    banco_criador_id=banco["id"],
                    nivel=NivelMercado(dados["nivel"]),
                    contribuicao_mensal=dados["contribuicao_mensal"],
                    participantes=dados["participantes"],
                    data_inicio=date.fromisoformat(dados["data_inicio"]),
                    candidaturas_ate=date.fromisoformat(dados["candidaturas_ate"]),
                ),
            )
            k = await mercado.publicar(s, k.id, uuid.UUID(publicador["id"]))
            segredo = mercado.segredo_do_sorteio(k)
        token = "fcm-token-" + secrets.token_hex(16)
        async with sessoes(engine)() as s:
            disp = await notificacoes.registar_dispositivo(s, p["id"], token, "android")
    return {
        ("utilizador", "bi_cifrado"): (p["id"], p["bi"]),
        ("utilizador", "nif_cifrado"): (p["id"], p["nif"]),
        ("utilizador", "totp_segredo_cifrado"): (p["id"], p["totp"]),
        ("conta_bancaria", "numero_cifrado"): (p["conta_id"], p["conta"]),
        ("operador", "totp_segredo_cifrado"): (uuid.UUID(criador["id"]), criador["totp"]),
        ("kixikila", "segredo_sorteio_cifrado"): (k.id, segredo),
        ("dispositivo", "token_cifrado"): (disp.id, token),
    }


async def _ler(engine: AsyncEngine, tabela: str, coluna: str, id_linha: uuid.UUID) -> bytes:
    async with engine.connect() as conn:
        valor = await conn.scalar(
            text(f"SELECT {coluna} FROM {tabela} WHERE id = :id"),  # noqa: S608
            {"id": id_linha},
        )
    return bytes(valor)


async def _para_o_formato_antigo(
    engine: AsyncEngine, linhas: dict[tuple[str, str], tuple[uuid.UUID, str]]
) -> None:
    """Como o dono (o utilizador do contentor): o trigger do sorteio desliga-se só aqui e
    volta ao estado da migração (ENABLE ALWAYS, 0006)."""
    assert await _estado_trigger(engine) == "A"
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE kixikila DISABLE TRIGGER trg_kixikila_sorteio"))
        for (tabela, coluna), (id_linha, valor) in linhas.items():
            await conn.execute(
                text(f"UPDATE {tabela} SET {coluna} = :v WHERE id = :id"),  # noqa: S608
                {"v": _legado(valor, CAMPOS[tabela, coluna].campo), "id": id_linha},
            )
        await conn.execute(text("ALTER TABLE kixikila ENABLE ALWAYS TRIGGER trg_kixikila_sorteio"))


async def _estado_trigger(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        estado = await conn.scalar(
            text("SELECT tgenabled::text FROM pg_trigger WHERE tgname = 'trg_kixikila_sorteio'")
        )
    assert isinstance(estado, str)
    return estado


async def test_recifrar_campos_formato_novo_idempotente_e_auditado(
    engine_isolado: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    linhas = await _cenario(engine_isolado)
    # As escritas da aplicação já saem no formato atual, presas à linha.
    for (tabela, coluna), (id_linha, valor) in linhas.items():
        dados = await _ler(engine_isolado, tabela, coluna, id_linha)
        assert dados[:2] == bytes([2, 1]), (tabela, coluna)
        assert decifrar(dados, CAMPOS[tabela, coluna].campo, id_linha=id_linha) == valor

    await _para_o_formato_antigo(engine_isolado, linhas)
    estado_antes = await _estado_trigger(engine_isolado)
    monkeypatch.setattr(cli, "SessionLocal", sessoes(engine_isolado))
    assert await cli._recifrar_campos(argparse.Namespace(lote=1)) == 0
    saida = capsys.readouterr().out
    for tabela, coluna in linhas:
        assert f"{tabela}.{coluna}: 1 recifradas, 0 falhadas" in saida
    for (tabela, coluna), (id_linha, valor) in linhas.items():
        assert valor not in saida and str(id_linha) not in saida
        dados = await _ler(engine_isolado, tabela, coluna, id_linha)
        assert dados[:2] == bytes([2, 1]), (tabela, coluna)
        campo = CAMPOS[tabela, coluna].campo
        assert decifrar(dados, campo, id_linha=id_linha) == valor
        with pytest.raises(InvalidTag):  # preso à linha: com outro id não decifra
            decifrar(dados, campo, id_linha=uuid7())

    # Idempotente: a segunda execução não toca em nada.
    antes = {k: await _ler(engine_isolado, *k, v[0]) for k, v in linhas.items()}
    assert await cli._recifrar_campos(argparse.Namespace(lote=500)) == 0
    assert "1 recifradas" not in capsys.readouterr().out
    for k, v in linhas.items():
        assert await _ler(engine_isolado, *k, v[0]) == antes[k]

    async with engine_isolado.connect() as conn:
        auditoria = (
            await conn.execute(
                text(
                    "SELECT entidade, ator, depois::text AS depois FROM auditoria"
                    " WHERE acao = 'recifrar_campos'"
                )
            )
        ).all()
        suspensoes = (
            await conn.execute(
                text(
                    "SELECT entidade, entidade_id, ator, depois::text AS depois FROM auditoria"
                    " WHERE acao = 'recifrar_campos_trigger_suspenso'"
                )
            )
        ).all()
    # O trigger do sorteio voltou ao estado real de antes (ENABLE ALWAYS).
    assert await _estado_trigger(engine_isolado) == estado_antes == "A"
    # Um evento por lote com o trigger suspenso (lote=1: uma kixikila, um lote).
    assert [(s.entidade, s.entidade_id, s.ator) for s in suspensoes] == [
        ("kixikila", "trg_kixikila_sorteio", "cli:recifrar-campos")
    ]
    assert '"linhas_recifradas": 1' in suspensoes[0].depois
    # Uma linha por UPDATE (o utilizador tem três colunas: três UPDATEs).
    assert sorted(a.entidade for a in auditoria) == sorted(t for t, _ in linhas)
    assert {a.ator for a in auditoria} == {"cli:recifrar-campos"}
    for a in auditoria:
        assert "[omitido]" in a.depois
        assert not any(v in a.depois for _, v in linhas.values())

    # O segredo do sorteio continua imutável para a aplicação.
    k_id = linhas["kixikila", "segredo_sorteio_cifrado"][0]
    with pytest.raises(DBAPIError, match="imutável"):
        async with engine_isolado.begin() as conn:
            await conn.execute(
                text("UPDATE kixikila SET segredo_sorteio_cifrado = 'x' WHERE id = :id"),
                {"id": k_id},
            )


async def test_cifrado_trocado_entre_linhas_nao_decifra_e_conta_como_falhado(
    engine_isolado: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    banco = await criar_banco(engine_isolado)
    a = await _utilizador(engine_isolado, banco["id"])
    b = await _utilizador(engine_isolado, banco["id"])
    # O BI de A copiado para B (o ataque que o id da linha no AAD impede).
    bi_de_a = await _ler(engine_isolado, "utilizador", "bi_cifrado", a["id"])
    async with engine_isolado.begin() as conn:
        await conn.execute(
            text("UPDATE utilizador SET bi_cifrado = :v WHERE id = :id"),
            {"v": bi_de_a, "id": b["id"]},
        )
    with pytest.raises(InvalidTag):
        decifrar(bi_de_a, "utilizador.bi", id_linha=b["id"])
    # E uma linha antiga que não decifra (adulterada): fica como está, conta como falhada.
    adulterado = bytearray(_legado(b["nif"], "utilizador.nif"))
    adulterado[-1] ^= 1
    async with engine_isolado.begin() as conn:
        await conn.execute(
            text("UPDATE utilizador SET nif_cifrado = :v WHERE id = :id"),
            {"v": bytes(adulterado), "id": b["id"]},
        )
    monkeypatch.setattr(cli, "SessionLocal", sessoes(engine_isolado))
    assert await cli._recifrar_campos(argparse.Namespace(lote=500)) == 1
    assert "utilizador.nif_cifrado: 0 recifradas, 1 falhadas" in capsys.readouterr().out
    assert await _ler(engine_isolado, "utilizador", "nif_cifrado", b["id"]) == bytes(adulterado)


async def test_papel_da_app_recifra_tudo_menos_o_segredo_do_sorteio(
    engine_isolado: AsyncEngine,
) -> None:
    """Com as permissões do kixi_app (permissoes.sql: UPDATE, sem ser dono), as colunas sem
    trigger de imutabilidade recifram-se; o segredo do sorteio exige o dono (kixi_migracao)."""
    linhas = await _cenario(engine_isolado)
    await _para_o_formato_antigo(engine_isolado, linhas)
    tabelas = sorted({t for t, _ in linhas})
    async with engine_isolado.begin() as conn:
        await conn.execute(
            text(
                "DO $$ BEGIN CREATE ROLE kixi_teste_recifrar NOLOGIN;"
                " EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
        await conn.execute(
            text(f"GRANT SELECT, INSERT, UPDATE ON {', '.join(tabelas)} TO kixi_teste_recifrar")
        )
    url = engine_isolado.url.render_as_string(hide_password=False)
    como_app = create_async_engine(url, poolclass=NullPool)

    @event.listens_for(como_app.sync_engine, "connect")
    def _papel(ligacao: Any, _registo: Any) -> None:
        # Fora de transação: um SET dentro de uma que depois se desfaz seria desfeito também.
        ligacao.autocommit = True
        cursor = ligacao.cursor()
        cursor.execute("SET ROLE kixi_teste_recifrar")
        cursor.close()
        ligacao.autocommit = False

    try:
        with em_contexto("cli:recifrar-campos"):
            for (tabela, coluna), (id_linha, _valor) in linhas.items():
                campo = CAMPOS[tabela, coluna]
                async with sessoes(como_app)() as s:
                    if campo.gatilhos_a_suspender:
                        with pytest.raises(RecifragemRecusada, match="kixi_migracao"):
                            await recifrar_campo(s, campo, registar_evento=registar_evento)
                        continue
                    r = await recifrar_campo(s, campo, registar_evento=registar_evento)
                    assert r.recifradas == 1
                dados = await _ler(engine_isolado, tabela, coluna, id_linha)
                assert dados[:2] == bytes([2, 1])
    finally:
        await como_app.dispose()
    k_id = linhas["kixikila", "segredo_sorteio_cifrado"][0]
    assert (await _ler(engine_isolado, "kixikila", "segredo_sorteio_cifrado", k_id))[0] == 1


async def test_trigger_ja_desligado_recusa_a_recifragem(
    engine_isolado: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """B2: alguém desligou o trigger fora do comando: recusa e avisa, não o "repõe"."""
    linhas = await _cenario(engine_isolado)
    await _para_o_formato_antigo(engine_isolado, linhas)
    async with engine_isolado.begin() as conn:
        await conn.execute(text("ALTER TABLE kixikila DISABLE TRIGGER trg_kixikila_sorteio"))
    monkeypatch.setattr(cli, "SessionLocal", sessoes(engine_isolado))
    assert await cli._recifrar_campos(argparse.Namespace(lote=500)) == 1
    erro = capsys.readouterr().err
    assert "trg_kixikila_sorteio já está desligado" in erro
    assert "SELECT" not in erro and "ALTER" not in erro
    assert "já está desligado" in caplog.text
    assert await _estado_trigger(engine_isolado) == "D"  # não mexeu
    k_id = linhas["kixikila", "segredo_sorteio_cifrado"][0]
    assert (await _ler(engine_isolado, "kixikila", "segredo_sorteio_cifrado", k_id))[0] == 1


async def test_tabela_ocupada_desiste_sem_traceback(
    engine_isolado: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """B2: com a kixikila trancada por outra transação, o ALTER TABLE espera `lock_timeout`
    e tenta outra vez; depois desiste com uma mensagem limpa, sem SQL."""
    linhas = await _cenario(engine_isolado)
    await _para_o_formato_antigo(engine_isolado, linhas)
    monkeypatch.setattr(recifragem, "ESPERA_TRINCO", "100ms")
    monkeypatch.setattr(recifragem, "_ESPERA_ENTRE_TENTATIVAS", 0)
    monkeypatch.setattr(cli, "SessionLocal", sessoes(engine_isolado))
    async with engine_isolado.connect() as outra:
        await outra.execute(text("LOCK TABLE kixikila IN ROW EXCLUSIVE MODE"))
        assert await cli._recifrar_campos(argparse.Namespace(lote=500)) == 1
        await outra.rollback()
    erro = capsys.readouterr().err
    assert "kixikila.segredo_sorteio_cifrado: a tabela esteve ocupada em 3 tentativas" in erro
    assert "SELECT" not in erro and "ALTER" not in erro and "Traceback" not in erro
    assert await _estado_trigger(engine_isolado) == "A"
    # Livre a tabela, a mesma execução passa.
    assert await cli._recifrar_campos(argparse.Namespace(lote=500)) == 0
