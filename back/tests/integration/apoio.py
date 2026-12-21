"""Auxiliares partilhados pelos testes de integração da API de autenticação."""

import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from kixi.core.db import uuid7
from kixi.modules.notificacoes.service import MensageiroMemoria

PALAVRA_PASSE = "kixikila-segura-2026"


def hoje_luanda() -> date:
    """O dia em Angola, como a API (perto da meia-noite, o dia do sistema pode ser outro)."""
    return datetime.now(ZoneInfo("Africa/Luanda")).date()


def pedido_registo(banco: uuid.UUID, /, **alteracoes: Any) -> dict[str, Any]:
    sufixo = f"{uuid7().int % 10**8:08d}"
    pedido = {
        "nome_completo": "Maria Teresa dos Santos",
        "data_nascimento": "1990-05-17",
        "bilhete_identidade": f"0{sufixo}la042",
        "nif": f"54{sufixo}",
        "telefone": f"9 {sufixo[:2]} {sufixo[2:5]} {sufixo[5:]}",
        "email": f"Maria.{sufixo}@Exemplo.ao",
        "banco_id": str(banco),
        "numero_conta": f"AO06 0040 0000 {sufixo} 1019 7",
        "palavra_passe": PALAVRA_PASSE,
        "aceita_termos_versao": "1.0",
        "aceita_partilha_com_banco": True,
        "aceita_debito_autorizado": True,
    }
    pedido.update(alteracoes)
    return pedido


def codigo_sms(mensageiro: MensageiroMemoria) -> str:
    sms = [m for m in mensageiro.enviadas if m.canal == "sms"][-1]
    correspondencia = re.search(r"\b(\d{6})\b", sms.texto)
    assert correspondencia
    return correspondencia.group(1)


def token_email(mensageiro: MensageiroMemoria) -> str:
    email = [m for m in mensageiro.enviadas if m.canal == "email"][-1]
    correspondencia = re.search(r"#token=([\w-]+)", email.texto)
    assert correspondencia
    return correspondencia.group(1)


# --- S1/S2: operadores, participantes validados e kixikilas ------------------------------------

SALARIO_PADRAO = 85_000_000  # 850.000 Kz em cêntimos (mockup B04)


async def operador(engine: Any, papel: Any, banco: uuid.UUID | None = None) -> dict[str, str]:
    """Cria um operador e devolve o cabeçalho com um token de acesso válido."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from kixi.core.contexto import em_contexto
    from kixi.core.db import SessaoKixi
    from kixi.core.security import emitir_token_acesso
    from kixi.modules.identidade.service import criar_operador

    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    email = f"op.{uuid.uuid4().hex[:8]}@exemplo.ao"
    with em_contexto("cli:criar-operador"):
        async with sessoes() as session:
            operador_id, uri = await criar_operador(
                session,
                nome="Operador de teste",
                email=email,
                papel=papel,
                palavra_passe=PALAVRA_PASSE,
                banco_id=banco,
            )
    token = emitir_token_acesso(
        str(operador_id), papel, str(banco) if banco else None, sessao_id=str(uuid7())
    )
    import pyotp

    # `totp`: o segredo, para os testes do step-up (aprovar lotes, S4).
    return {
        "id": str(operador_id),
        "Authorization": f"Bearer {token}",
        "totp": pyotp.parse_uri(uri).secret,
        "email": email,
    }


def cab(quem: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": quem["Authorization"]}


async def mercado(api: Any, quem: dict[str, Any], **params: Any) -> list[dict[str, Any]]:
    """`GET /kixikilas` (RNF-16, paginado) com todas as páginas, a seguir o cursor. A BD dos
    testes de integração é partilhada: a kixikila de um teste pode não estar na 1.ª página."""
    itens: list[dict[str, Any]] = []
    cursor = None
    while True:
        consulta = {"limite": 100, **params, **({"cursor": cursor} if cursor else {})}
        r = await api.get("/api/v1/kixikilas", headers=cab(quem), params=consulta)
        assert r.status_code == 200, r.text
        itens += r.json()["itens"]
        cursor = r.json()["proximo_cursor"]
        if cursor is None:
            return itens


async def participante_com_sessao(
    api: Any, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> dict[str, Any]:
    """Registado, telefone verificado e com sessão aberta."""
    pedido = pedido_registo(banco_id)
    corpo = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    desafio = (
        await api.post(
            "/api/v1/auth/login",
            json={"identificador": pedido["email"], "palavra_passe": PALAVRA_PASSE},
        )
    ).json()["desafio_id"]
    tokens = (
        await api.post(
            "/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
        )
    ).json()
    return {
        **pedido,
        "id": corpo["utilizador_id"],
        "Authorization": f"Bearer {tokens['access_token']}",
    }


async def validar(
    api: Any, analista: dict[str, str], participante: dict[str, Any], salario: int = SALARIO_PADRAO
) -> None:
    """O banco aprova a validação do participante (S1)."""
    fila = (
        await api.get(
            "/api/v1/banco/validacoes", headers=cab(analista), params={"estado": "pendente"}
        )
    ).json()
    [validacao] = [v for v in fila if v["cliente"] == participante["nome_completo"]][-1:]
    r = await api.post(
        f"/api/v1/banco/validacoes/{validacao['id']}/decisao",
        headers=cab(analista),
        json={
            "aprovado": True,
            "salario_mensal_liquido": salario,
            "titularidade_confirmada": True,
            "credito_regular": True,
        },
    )
    assert r.status_code == 204, r.text


KZ = 100  # cêntimos


def _primeiro_dia_depois(dia: date) -> date:
    """Início no dia 1 (como no O03): o primeiro D0 fica depois do início e há folga para a
    análise e os mandatos antes do primeiro D−5."""
    return date(dia.year + dia.month // 12, dia.month % 12 + 1, 1)


def kixikila_nova(banco_id: uuid.UUID, **alteracoes: Any) -> dict[str, Any]:
    hoje = hoje_luanda()
    dados = {
        "banco_criador_id": str(banco_id),
        "nivel": "terciario",
        "contribuicao_mensal": 100_000 * KZ,
        "participantes": 4,
        "data_inicio": _primeiro_dia_depois(hoje + timedelta(days=40)).isoformat(),
        "candidaturas_ate": (hoje + timedelta(days=20)).isoformat(),
    }
    dados.update(alteracoes)
    return dados


async def kixikila_publicada(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    banco_id: uuid.UUID,
    **alteracoes: Any,
) -> dict[str, Any]:
    r = await api.post(
        "/api/v1/admin/kixikilas", headers=cab(criador), json=kixikila_nova(banco_id, **alteracoes)
    )
    assert r.status_code == 201, r.text
    k = r.json()
    r = await api.post(f"/api/v1/admin/kixikilas/{k['id']}/publicar", headers=cab(publicador))
    assert r.status_code == 200, r.text
    published: dict[str, Any] = r.json()
    return published


async def candidatar(
    api: httpx.AsyncClient,
    quem: dict[str, Any],
    kixikila: str,
    chave: str | None = None,
    preferencias: list[int] | None = None,
) -> httpx.Response:
    return await api.post(
        f"/api/v1/kixikilas/{kixikila}/candidaturas",
        headers={**cab(quem), "Idempotency-Key": chave or uuid.uuid4().hex},
        json={"preferencias": preferencias or [1, 2]},
    )


# --- S4: CLKC ---------------------------------------------------------------------------------


async def criar_banco(
    engine: Any, *, dia_salario: int = 25, custodia: bool = False, nome: str = "Banco Teste"
) -> dict[str, Any]:
    from sqlalchemy import text

    banco = uuid7()
    codigo = banco.hex[-8:].upper()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :codigo, :nome, :dia, :custodia, true)"
            ),
            {"id": banco, "codigo": codigo, "nome": nome, "dia": dia_salario, "custodia": custodia},
        )
    return {"id": banco, "codigo": codigo}


async def assinar_mandato(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, quem: dict[str, Any], candidatura: str
) -> httpx.Response:
    from kixi.modules.parametros.service import parametros_ordem

    r = await api.post(f"/api/v1/candidaturas/{candidatura}/mandato/codigo", headers=cab(quem))
    assert r.status_code == 200, r.text
    return await api.post(
        f"/api/v1/candidaturas/{candidatura}/mandato",
        headers=cab(quem),
        json={
            "aceito": True,
            "versao_texto": parametros_ordem().versao_texto_mandato,
            "desafio_id": r.json()["desafio_id"],
            "codigo": codigo_sms(mensageiro),
        },
    )


async def kixikila_ativa(
    api: httpx.AsyncClient,
    engine: Any,
    mensageiro: MensageiroMemoria,
    *,
    banco_criador: uuid.UUID,
    bancos: list[uuid.UUID],
    contribuicao: int = 100_000 * KZ,
    nivel: str = "terciario",
    **alteracoes: Any,
) -> dict[str, Any]:
    """Uma kixikila ativa pela API (S2/S3): publicada, um participante validado por banco
    da lista (pela ordem), todas as candidaturas aprovadas, ordem sorteada e mandatos.
    `alteracoes` vão para a criação (ex.: `data_inicio`, S5)."""
    from kixi.core.security import Papel

    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    analistas = {b: await operador(engine, Papel.BANCO_ANALISTA, b) for b in set(bancos)}
    k = await kixikila_publicada(
        api,
        criador,
        publicador,
        banco_criador,
        participantes=len(bancos),
        contribuicao_mensal=contribuicao,
        nivel=nivel,
        **alteracoes,
    )
    participantes = []
    for posicao, banco in enumerate(bancos, start=1):
        p = await participante_com_sessao(api, mensageiro, banco)
        await validar(api, analistas[banco], p)
        r = await candidatar(api, p, k["id"], preferencias=[posicao])
        assert r.status_code == 201, r.text
        participantes.append({**p, "candidatura": r.json()["id"], "banco": banco})
    for p in participantes:
        r = await api.post(
            f"/api/v1/banco/candidaturas/{p['candidatura']}/decisao",
            headers=cab(analistas[p["banco"]]),
            json={"aprovado": True},
        )
        assert r.status_code == 200, r.text
    for p in participantes:
        r = await assinar_mandato(api, mensageiro, p, p["candidatura"])
        assert r.status_code == 200, r.text
    minhas = (await api.get("/api/v1/me/participacoes", headers=cab(participantes[0]))).json()
    assert [m["kixikila_estado"] for m in minhas if m["kixikila_id"] == k["id"]] == ["ativa"]
    return {"kixikila": k, "participantes": participantes, "analistas": analistas}


class GatewaySimulado:
    """O lado do gateway e do banco nos testes: lê o que o backend pôs na fila (envelopes
    `gateway.enviar_lote`) e devolve as mensagens do contrato, cifradas."""

    def __init__(self, fila: Any) -> None:
        self.fila = fila
        self.lidos = 0

    def novos_lotes(self) -> list[dict[str, Any]]:
        from kixi.core.envelope import abrir

        novos = self.fila.enviadas[self.lidos :]
        self.lidos = len(self.fila.enviadas)
        lotes = []
        for tarefa, args, fila in novos:
            assert (tarefa, fila) == ("gateway.enviar_lote", "gateway")
            lotes.append(abrir("enviar_lote", args[0], "lote_id"))
        return lotes

    @staticmethod
    def envio(
        lote: dict[str, Any], ok: bool = True, resultado: str | None = None
    ) -> dict[str, Any]:
        """Contrato v1.1: `resultado` é `enviado`, `falhado` ou `incerto` (por omissão,
        `enviado` com `ok` e `falhado` sem)."""
        import secrets

        from kixi.core.envelope import selar

        resultado = resultado or ("enviado" if ok else "falhado")
        ok = resultado == "enviado"
        sha = secrets.token_hex(32) if resultado != "falhado" else None
        return selar(
            "registar_envio",
            lote["lote_id"],
            {
                "lote_id": lote["lote_id"],
                "banco": lote["banco"],
                "ok": ok,
                "resultado": resultado,
                "erro": None if ok else f"sftp_{resultado}",
                "nome": f"KIXI_{lote['banco']}_{lote['tipo']}.csv.pgp" if sha else None,
                "sha256": sha,
                "caminho_objeto": f"envio/{lote['banco']}/x" if sha else None,
                "enviado_em": "2026-12-04T06:00:03+01:00" if ok else None,
            },
        )

    @staticmethod
    def extrato(
        banco: str, dia: Any, saldo_final: int, *, saldo_inicial: int = 0, valido: bool = True
    ) -> dict[str, Any]:
        """Contrato v1.1: o extrato da conta FLG do banco de custódia."""
        import secrets

        from kixi.core.envelope import selar

        sha = secrets.token_hex(32)
        return selar(
            "importar_extrato",
            sha,
            {
                "banco": banco,
                "nome": "EXT.csv.pgp",
                "sha256": sha,
                "caminho_objeto": f"retorno/{banco}/ext",
                "recebido_em": "2026-12-05T10:00:00+01:00",
                "valido": valido,
                "erro": None if valido else "assinatura_invalida",
                "data": dia.isoformat(),
                "saldo_inicial": saldo_inicial,
                "saldo_final": saldo_final,
                "movimentos": [{"referencia": "MOV", "valor": saldo_final - saldo_inicial}],
            },
        )

    @staticmethod
    def retorno(
        banco: str,
        registos: list[dict[str, Any]],
        *,
        lote_id: str | None = None,
        valido: bool = True,
        sha256: str | None = None,
    ) -> dict[str, Any]:
        import secrets

        from kixi.core.envelope import selar

        sha = sha256 or secrets.token_hex(32)
        return selar(
            "importar_retorno",
            sha,
            {
                "banco": banco,
                "nome": "RET.csv.pgp",
                "sha256": sha,
                "caminho_objeto": f"retorno/{banco}/x",
                "recebido_em": "2026-12-05T10:00:00+01:00",
                "valido": valido,
                "erro": None if valido else "assinatura_invalida",
                "lote_id": lote_id,
                "registos": registos if valido else [],
            },
        )

    @staticmethod
    def executados(lote: dict[str, Any], exceto: set[str] | None = None) -> list[dict[str, Any]]:
        return [
            {
                "referencia": r["referencia"],
                "estado": "executado",
                "valor": r["valor"],
                "motivo": "",
            }
            for r in lote["registos"]
            if r["referencia"] not in (exceto or set())
        ]


def sessoes(engine: Any) -> Any:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from kixi.core.db import SessaoKixi

    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)


async def correr(engine: Any, caso: Any, *args: Any, ator: str = "job:teste") -> Any:
    """Um caso de uso numa sessão nova, como um job (ou um operador, com `ator`)."""
    from kixi.core.contexto import em_contexto

    with em_contexto(ator):
        async with sessoes(engine)() as session:
            return await caso(session, *args)


async def extrato_que_confere(engine: Any, banco: str, dia: Any, diferenca: int = 0) -> Any:
    """O banco de custódia envia o extrato do FLG com o saldo do razão nesse dia (mais uma
    `diferenca`, para simular dinheiro que não chegou)."""
    from kixi.modules.liquidacao import lancamentos
    from kixi.modules.liquidacao import service as liquidacao
    from kixi.modules.razao import service as razao

    async with sessoes(engine)() as session:
        saldo = await razao.saldo(session, lancamentos.FLG, dia)
    return await correr(
        engine,
        liquidacao.importar_extrato,
        GatewaySimulado.extrato(banco, dia, saldo + diferenca),
    )


def sem_dados_pessoais(avisos: list[Any], pessoas: list[dict[str, Any]]) -> None:
    """Notificações (S5): só os campos do modelo, e nada de BI, NIF, conta, telefone,
    e-mail ou nome dos participantes."""
    import json

    from kixi.modules.notificacoes.domain import MODELOS

    for aviso in avisos:
        assert set(aviso.parametros) <= MODELOS[aviso.evento].campos
        texto = json.dumps(aviso.parametros, ensure_ascii=False)
        for p in pessoas:
            for campo in ("bilhete_identidade", "nif", "email", "nome_completo"):
                assert str(p[campo]).lower() not in texto.lower()
            for campo in ("numero_conta", "telefone"):
                assert re.sub(r"\D", "", p[campo])[-9:] not in re.sub(r"\D", "", texto)
