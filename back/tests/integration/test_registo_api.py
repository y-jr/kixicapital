"""Registo e verificação da conta pela API (RF-AUT-01, 02, 06; RNF-07, RNF-09, RNF-13).

A secção 14 não tem TC para RF-AUT-01, 02 e 06; os testes têm o nome do RF. O limite de
envios de OTP é do TC-18.
"""

import re
import uuid
from datetime import date
from typing import Any

import httpx
import pytest
from apoio import codigo_sms, pedido_registo, token_email
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.cifra import decifrar, hash_pesquisa
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


async def _utilizador(engine: AsyncEngine, utilizador_id: str) -> dict[str, Any]:
    async with engine.connect() as conn:
        linha = (
            await conn.execute(
                text("SELECT * FROM utilizador WHERE id = :id"), {"id": utilizador_id}
            )
        ).one()
    return dict(linha._mapping)


# --- RF-AUT-01, 06: registo -----------------------------------------------------------------


async def test_registo_cifra_os_dados_e_envia_codigo_e_ligacao(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    pedido = pedido_registo(banco_id)
    r = await api.post("/api/v1/auth/registo", json=pedido)
    assert r.status_code == 201, r.text
    corpo = r.json()

    u = await _utilizador(engine, corpo["utilizador_id"])
    bi = pedido["bilhete_identidade"].upper()
    assert u["estado"] == "pendente"
    assert u["telefone"] == "+244" + re.sub(r"\D", "", pedido["telefone"])
    assert u["email"] == pedido["email"].lower()
    assert u["data_nascimento"] == date(1990, 5, 17)
    # RNF-07: BI e NIF cifrados, pesquisáveis só por HMAC.
    assert decifrar(u["bi_cifrado"], "utilizador.bi", id_linha=u["id"]) == bi
    assert bi.encode() not in u["bi_cifrado"]
    assert u["bi_hash"] == hash_pesquisa(bi, "bi")
    assert decifrar(u["nif_cifrado"], "utilizador.nif", id_linha=u["id"]) == pedido["nif"]
    assert u["hash_palavra_passe"].startswith("$argon2id$")
    # RF-AUT-06: versão e data de cada consentimento.
    assert u["termos_versao"] == "1.0"
    assert u["termos_aceites_em"] and u["consentimento_partilha_banco_em"]
    assert u["consentimento_debito_em"]

    async with engine.connect() as conn:
        conta = (
            await conn.execute(
                text("SELECT * FROM conta_bancaria WHERE utilizador_id = :id"),
                {"id": corpo["utilizador_id"]},
            )
        ).one()
    numero = re.sub(r"\D", "", pedido["numero_conta"])[2:]  # sem o "06" do AO06
    assert decifrar(conta.numero_cifrado, "conta_bancaria.numero", id_linha=conta.id) == numero

    canais = sorted(m.canal for m in mensageiro.enviadas)
    assert canais == ["email", "sms"]
    assert [m.destino for m in mensageiro.enviadas if m.canal == "sms"] == [u["telefone"]]


async def test_registo_fica_auditado_sem_dados_pessoais(
    api: httpx.AsyncClient, engine: AsyncEngine, banco_id: uuid.UUID
) -> None:
    pedido = pedido_registo(banco_id)
    r = await api.post("/api/v1/auth/registo", json=pedido)
    utilizador_id = r.json()["utilizador_id"]

    async with engine.connect() as conn:
        registos = (
            await conn.execute(
                text(
                    "SELECT acao, host(ip) AS ip, depois::text AS depois FROM auditoria"
                    " WHERE entidade = 'utilizador' AND entidade_id = :id"
                ),
                {"id": utilizador_id},
            )
        ).all()
    [registo] = registos
    assert registo.acao == "registar_participante"
    assert registo.ip == "10.9.8.7"
    for valor in (pedido["bilhete_identidade"].upper(), pedido["nif"], "Maria", "Exemplo"):
        assert valor.lower() not in registo.depois.lower(), valor


async def test_registo_repetido_parece_igual_e_avisa_o_titular(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    redis: Redis,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    # M1 da revisão S0 passo 3: a resposta não diz que os dados já têm conta.
    pedido = pedido_registo(banco_id)
    primeiro = await api.post("/api/v1/auth/registo", json=pedido)
    await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": primeiro.json()["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    mensageiro.enviadas.clear()

    outro = pedido_registo(banco_id, email=pedido["email"].upper())
    r = await api.post("/api/v1/auth/registo", json=outro)
    assert r.status_code == 201
    assert set(r.json()) == set(primeiro.json())

    # Nenhum SMS; o titular recebe um aviso por e-mail.
    assert [(m.canal, m.destino) for m in mensageiro.enviadas] == [
        ("email", pedido["email"].lower())
    ]
    # O desafio falso comporta-se como um verdadeiro, mas nenhum código o resolve.
    desafio = r.json()["desafio_id"]
    reenvio = await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": desafio})
    assert (reenvio.status_code, reenvio.json()["code"]) == (429, "reenvio_cedo")
    await redis.delete(f"otp_reenvio:{desafio}")
    assert (
        await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": desafio})
    ).status_code == 202
    for codigo in ("000000", "123456"):
        r = await api.post(
            "/api/v1/auth/otp/verificar", json={"desafio_id": desafio, "codigo": codigo}
        )
        assert r.status_code == 400
    async with engine.connect() as conn:
        contas = await conn.scalar(
            text("SELECT count(*) FROM utilizador WHERE email = :e"), {"e": pedido["email"].lower()}
        )
    assert contas == 1


async def test_registo_pendente_antigo_liberta_os_dados(
    api: httpx.AsyncClient, engine: AsyncEngine, banco_id: uuid.UUID
) -> None:
    # M4: quem regista dados de outra pessoa e nunca verifica o telefone não os ocupa
    # para sempre (24 h, a confirmar).
    pedido = pedido_registo(banco_id)
    antigo = (await api.post("/api/v1/auth/registo", json=pedido)).json()["utilizador_id"]
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE utilizador SET criado_em = now() - interval '25 hours' WHERE id = :id"),
            {"id": antigo},
        )

    novo = (await api.post("/api/v1/auth/registo", json=pedido)).json()["utilizador_id"]
    async with engine.connect() as conn:
        ids = (
            (
                await conn.execute(
                    text("SELECT id::text FROM utilizador WHERE email = :e"),
                    {"e": pedido["email"].lower()},
                )
            )
            .scalars()
            .all()
        )
        apagado = await conn.scalar(
            text(
                "SELECT acao FROM auditoria WHERE entidade = 'utilizador' AND entidade_id = :id"
                " AND depois IS NULL"
            ),
            {"id": antigo},
        )
    assert ids == [novo] and novo != antigo
    assert apagado == "expirar_registo_pendente"


@pytest.mark.parametrize(
    ("alteracao", "codigo"),
    [
        ({"telefone": "12345"}, "dados_invalidos"),
        ({"telefone": "+244 812 345 678"}, "telefone_invalido"),
        ({"bilhete_identidade": "00471826LA0411"}, "bi_invalido"),
        ({"data_nascimento": "2015-01-01"}, "idade_minima"),
        ({"palavra_passe": "curta-demai"}, "palavra_passe_fraca"),
        ({"aceita_debito_autorizado": False}, "consentimento_obrigatorio"),
        ({"aceita_partilha_com_banco": False}, "consentimento_obrigatorio"),
        ({"banco_id": str(uuid.UUID(int=1))}, "banco_invalido"),
    ],
    ids=[
        "telefone-curto",
        "telefone-nao-movel",
        "bi",
        "menor",
        "palavra-passe",
        "sem-debito",
        "sem-partilha",
        "banco",
    ],
)
async def test_registo_recusa_dados_invalidos(
    api: httpx.AsyncClient, banco_id: uuid.UUID, alteracao: dict[str, Any], codigo: str
) -> None:
    r = await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id, **alteracao))
    assert r.status_code == 422, r.text
    assert r.json()["code"] == codigo


async def test_erro_de_validacao_nao_ecoa_os_dados_enviados(
    api: httpx.AsyncClient, banco_id: uuid.UUID
) -> None:
    # RNF-13: a resposta por omissão do FastAPI devolvia o `input` (BI, palavra-passe).
    pedido = pedido_registo(banco_id, bilhete_identidade="004718263LA041" * 3, palavra_passe=1234)
    r = await api.post("/api/v1/auth/registo", json=pedido)
    assert r.status_code == 422
    assert "004718263LA041" not in r.text
    assert {c["campo"] for c in r.json()["campos"]} == {"bilhete_identidade", "palavra_passe"}


async def test_registo_limitado_por_ip(api: httpx.AsyncClient, banco_id: uuid.UUID) -> None:
    # RNF-09: 10 por hora por IP (parâmetro a confirmar); o 11.º é recusado.
    for _ in range(10):
        await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id, telefone="812345678"))
    r = await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 0


# --- RF-AUT-02: telefone por OTP ------------------------------------------------------------


async def test_codigo_certo_verifica_o_telefone_e_ativa_a_conta(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    codigo = codigo_sms(mensageiro)

    pedido = {"desafio_id": corpo["desafio_id"], "codigo": codigo}
    r = await api.post("/api/v1/auth/otp/verificar", json=pedido)
    assert r.status_code == 204, r.text
    u = await _utilizador(engine, corpo["utilizador_id"])
    assert u["estado"] == "ativo"
    assert u["telefone_verificado_em"] is not None

    # Uso único.
    assert (await api.post("/api/v1/auth/otp/verificar", json=pedido)).status_code == 400


async def test_codigo_nao_fica_em_claro_no_redis(
    api: httpx.AsyncClient, redis: Redis, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    guardado = await redis.hgetall(f"otp:{corpo['desafio_id']}")
    assert codigo_sms(mensageiro) not in str(guardado)


async def test_tentativas_a_mais_invalidam_o_codigo(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    certo = codigo_sms(mensageiro)
    errado = f"{(int(certo) + 1) % 10**6:06d}"
    for _ in range(5):
        r = await api.post(
            "/api/v1/auth/otp/verificar", json={"desafio_id": corpo["desafio_id"], "codigo": errado}
        )
        assert r.status_code == 400
    r = await api.post(
        "/api/v1/auth/otp/verificar", json={"desafio_id": corpo["desafio_id"], "codigo": certo}
    )
    assert r.status_code == 400


async def test_reenviar_cedo_demais_e_recusado(api: httpx.AsyncClient, banco_id: uuid.UUID) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    r = await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": corpo["desafio_id"]})
    assert r.status_code == 429
    assert r.json()["code"] == "reenvio_cedo"


async def test_tc18_envios_de_otp_acima_do_limite_dao_429(
    api: httpx.AsyncClient, redis: Redis, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    desafio = corpo["desafio_id"]
    respostas = []
    for _ in range(5):
        await redis.delete(f"otp_reenvio:{desafio}")  # salta a espera entre reenvios
        r = await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": desafio})
        respostas.append((r.status_code, r.json().get("code")))
    # 1 envio no registo + 4 reenvios = 5 por hora; o 6.º é recusado.
    assert respostas[:4] == [(202, None)] * 4
    assert respostas[4] == (429, "demasiados_pedidos")

    # O último código enviado é o que vale.
    r = await api.post(
        "/api/v1/auth/otp/verificar", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
    )
    assert r.status_code == 204


# --- RF-AUT-02: e-mail por ligação ----------------------------------------------------------


async def test_ligacao_verifica_o_email_uma_so_vez(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()
    token = token_email(mensageiro)

    r = await api.post("/api/v1/auth/email/verificar", json={"token": token})
    assert r.status_code == 204
    assert (await _utilizador(engine, corpo["utilizador_id"]))["email_verificado_em"]
    r = await api.post("/api/v1/auth/email/verificar", json={"token": token})
    assert r.status_code == 400
    assert r.json()["code"] == "ligacao_invalida"


async def test_lista_publica_de_bancos_so_tem_os_ativos(
    api: httpx.AsyncClient, engine: AsyncEngine, banco_id: uuid.UUID
) -> None:
    inativo = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :codigo, 'Banco Fechado', 25, false, false)"
            ),
            {"id": inativo, "codigo": inativo.hex[-8:]},
        )
    r = await api.get("/api/v1/bancos")
    assert r.status_code == 200
    ids = {b["id"] for b in r.json()}
    assert str(banco_id) in ids and str(inativo) not in ids
    assert set(r.json()[0]) == {"id", "codigo", "nome"}
    assert r.headers["cache-control"] == "public, max-age=300"
