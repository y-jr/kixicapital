"""Notificações, preferências e dispositivos (RF-NOT-01 a 03). Migradas na 0010.

Minimização (Lei 22/11): a `notificacao` guarda o modelo, ids e parâmetros não pessoais; o
texto compõe-se no envio. O token de push fica cifrado (RNF-07), com um HMAC para a
unicidade.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId

CANAIS = ("sms", "email", "push", "inapp")
ESTADOS = ("pendente", "enviada", "falhou")
# Dado associado (AAD) da cifra do token de push (core/cifra.py).
CAMPO_CIFRA = "dispositivo.token"


def _lista(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class Notificacao(ComId, ComDatas, Base):
    """Uma mensagem por destinatário e canal (outbox transacional).

    Gravada na mesma transação do evento; o worker `kixi.notificacoes.enviar` envia-a
    depois do commit: pendente → enviada | falhou (5 tentativas com espera exponencial).
    Na caixa (`inapp`) nasce enviada. A chave (evento, referência, destinatário, canal) é
    única: reexecutar um job ou repetir um evento não duplica. A auditoria omite os
    `parametros` (0011): a retenção de 12 meses apaga-os de facto."""

    __tablename__ = "notificacao"
    __table_args__ = (
        UniqueConstraint("evento", "referencia", "destinatario", "canal"),
        CheckConstraint(f"canal IN ({_lista(CANAIS)})", name="canal"),
        CheckConstraint(f"estado IN ({_lista(ESTADOS)})", name="estado_valido"),
        CheckConstraint("(utilizador_id IS NULL) <> (operador_id IS NULL)", name="um_destinatario"),
        CheckConstraint(
            "destinatario = CASE WHEN utilizador_id IS NOT NULL"
            " THEN 'u:' || utilizador_id::text ELSE 'o:' || operador_id::text END",
            name="destinatario_coerente",
        ),
        CheckConstraint("canal = 'inapp' OR lida_em IS NULL", name="lida_so_na_caixa"),
        CheckConstraint(
            "canal <> 'inapp' OR utilizador_id IS NOT NULL", name="caixa_do_participante"
        ),
        CheckConstraint("tentativas BETWEEN 0 AND 20", name="tentativas"),
        CheckConstraint("estado <> 'enviada' OR enviada_em IS NOT NULL", name="enviada_com_data"),
        # O worker procura as pendentes que já podem sair.
        Index(
            "ix_notificacao_por_enviar",
            "proxima_tentativa_em",
            postgresql_where=text("estado = 'pendente'"),
        ),
        # A caixa (ecrã 15): as do participante, das mais recentes para as mais antigas.
        Index(
            "ix_notificacao_caixa",
            "utilizador_id",
            "id",
            postgresql_where=text("canal = 'inapp'"),
        ),
        Index("ix_notificacao_criado_em", "criado_em"),  # retenção
    )

    utilizador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("utilizador.id"))
    operador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    # "u:<id>" ou "o:<id>": entra na chave única (as colunas acima podem ser NULL).
    destinatario: Mapped[str] = mapped_column(String(40))
    canal: Mapped[str] = mapped_column(String(10))
    evento: Mapped[str] = mapped_column(String(60))  # o modelo (catálogo em domain.py)
    referencia: Mapped[str] = mapped_column(String(120))  # id do evento (ex.: participação)
    categoria: Mapped[str] = mapped_column(String(20))
    obrigatoria: Mapped[bool] = mapped_column(default=False)
    # Só ids e parâmetros não pessoais (domain.validar_dados).
    parametros: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    estado: Mapped[str] = mapped_column(String(12), default="pendente")
    tentativas: Mapped[int] = mapped_column(SmallInteger, default=0)
    proxima_tentativa_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enviada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    erro: Mapped[str | None] = mapped_column(String(60))  # código curto, sem dados pessoais
    lida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PreferenciasNotificacao(ComId, ComDatas, Base):
    """Ecrã 16 (RF-NOT-03): uma linha por participante. Sem linha, valem as de omissão
    (domain.Preferencias)."""

    __tablename__ = "preferencias_notificacao"

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), unique=True)
    sms_debitos_recebimentos: Mapped[bool] = mapped_column(default=True)
    novas_kixikilas: Mapped[bool] = mapped_column(default=False)


class Dispositivo(ComId, ComDatas, Base):
    """Token de push (FCM) de um telemóvel do participante (RF-NOT-02). Cifrado; o HMAC é
    único: um token de outra conta é recusado (409) até essa conta terminar a sessão.
    `sessao_familia_id`: a sessão em que foi registado; revogá-la (logout, reutilização do
    refresh, recuperação da palavra-passe) apaga o dispositivo (0011)."""

    __tablename__ = "dispositivo"
    __table_args__ = (CheckConstraint("plataforma IN ('android', 'ios')", name="plataforma"),)

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    plataforma: Mapped[str] = mapped_column(String(10))
    token_cifrado: Mapped[bytes]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    sessao_familia_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
