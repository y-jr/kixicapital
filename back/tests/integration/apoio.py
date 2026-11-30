"""Auxiliares partilhados pelos testes de integração da API de autenticação."""

import re
import uuid
from datetime import date, timedelta
from typing import Any

import httpx

from kixi.core.db import uuid7
from kixi.modules.notificacoes.service import MensageiroMemoria

PALAVRA_PASSE = "kixikila-segura-2026"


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
    with em_contexto("cli:criar-operador"):
        async with sessoes() as session:
            operador_id, _ = await criar_operador(
                session,
                nome="Operador de teste",
                email=f"op.{uuid.uuid4().hex[:8]}@exemplo.ao",
                papel=papel,
                palavra_passe=PALAVRA_PASSE,
                banco_id=banco,
            )
    token = emitir_token_acesso(
        str(operador_id), papel, str(banco) if banco else None, sessao_id=str(uuid7())
    )
    return {"id": str(operador_id), "Authorization": f"Bearer {token}"}


def cab(quem: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": quem["Authorization"]}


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
    hoje = date.today()
    dados = {
        "banco_criador_id": str(banco_id),
        "nivel": "terciario",
        "contribuicao_mensal": 100_000 * KZ,
        "participantes": 4,
        "data_inicio": _primeiro_dia_depois(hoje + timedelta(days=40)).isoformat(),
        "candidaturas_ate": (hoje + timedelta(days=20)).isoformat(),
        "dia_liquidacao": 25,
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
