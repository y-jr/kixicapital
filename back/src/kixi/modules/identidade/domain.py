"""Regras puras da conta (RF-AUT-01, RNF-06). Sem FastAPI, SQLAlchemy nem Redis."""

import re
from datetime import date

from kixi.core.excecoes import ErroNegocio

_TELEFONE = re.compile(r"(?:\+?244)?(9\d{8})")
_BI = re.compile(r"\d{9}[A-Z]{2}\d{3}")


def normalizar_telefone(telefone: str) -> str:
    """'923 555 121', '+244923555121' ou '244923555121' -> '+244923555121'.
    Só números móveis angolanos (começam por 9): é para onde vai o OTP por SMS."""
    limpo = re.sub(r"[\s().-]", "", telefone)
    correspondencia = _TELEFONE.fullmatch(limpo)
    if not correspondencia:
        raise ErroNegocio("telefone_invalido", "Indique um número de telemóvel angolano.")
    return f"+244{correspondencia.group(1)}"


def normalizar_bi(bi: str) -> str:
    limpo = re.sub(r"\s", "", bi).upper()
    if not _BI.fullmatch(limpo):
        raise ErroNegocio("bi_invalido", "O número do BI não é válido.")
    return limpo


def normalizar_conta(numero: str) -> str:
    """Só dígitos (o IBAN AO06 entra sem o prefixo). Formato a confirmar com os bancos."""
    limpo = re.sub(r"[\s.-]", "", numero).upper().removeprefix("AO06")
    if not re.fullmatch(r"\d{6,25}", limpo):
        raise ErroNegocio("conta_invalida", "O número de conta não é válido.")
    return limpo


def normalizar_email(email: str) -> str:
    return email.strip().lower()


def idade(nascimento: date, hoje: date) -> int:
    return (
        hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))
    )


def validar_idade(nascimento: date, hoje: date, minima: int) -> None:
    if nascimento > hoje or idade(nascimento, hoje) < minima:
        raise ErroNegocio("idade_minima", f"É preciso ter pelo menos {minima} anos.")


def validar_palavra_passe(palavra_passe: str, minimo: int, maximo: int, *proibidos: str) -> None:
    """ASVS L2 V2.1: comprimento mínimo, sem regras de composição, sem truncar; recusa a
    palavra-passe igual a dados da própria conta (e-mail, telefone, BI)."""
    if not minimo <= len(palavra_passe) <= maximo:
        raise ErroNegocio(
            "palavra_passe_fraca",
            f"A palavra-passe tem de ter entre {minimo} e {maximo} caracteres.",
        )
    if palavra_passe.strip().lower() in {p.lower() for p in proibidos if p}:
        raise ErroNegocio("palavra_passe_fraca", "A palavra-passe não pode ser um dado da conta.")


def atraso_progressivo(falhas: int, base_ms: int, maximo_ms: int) -> float:
    """RNF-09: segundos de espera depois da `falhas`-ésima falha do mesmo par (conta, IP).
    A 1.ª não espera; a partir da 2.ª, base × 2^(n−2), até ao teto."""
    if falhas < 2 or base_ms <= 0:
        return 0.0
    return min(base_ms * 2 ** min(falhas - 2, 16), maximo_ms) / 1000
