"""Auxiliares partilhados pelos testes de integração da API de autenticação."""

import re
import uuid
from typing import Any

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
