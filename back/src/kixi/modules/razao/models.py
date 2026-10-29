"""Tabelas do razão. São só de acrescento: a migração inicial cria triggers que recusam
UPDATE e DELETE em `transacao_razao` e `lancamento` (RF-RAZ-02, TC-13), e um trigger
diferido que verifica que cada transação soma zero (RF-RAZ-01)."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComId


class ContaRazao(ComId, Base):
    __tablename__ = "conta_razao"

    codigo: Mapped[str] = mapped_column(String(120), unique=True)  # ex.: comissao_a_pagar_banco:BAI
    tipo: Mapped[str] = mapped_column(String(40))
    dono_id: Mapped[str | None] = mapped_column(String(64))


class TransacaoRazao(ComId, Base):
    __tablename__ = "transacao_razao"

    tipo: Mapped[str] = mapped_column(String(40))
    referencia: Mapped[str] = mapped_column(String(120), index=True)
    chave_idempotencia: Mapped[str] = mapped_column(String(128), unique=True)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Lancamento(ComId, Base):
    __tablename__ = "lancamento"
    __table_args__ = (CheckConstraint("valor <> 0", name="ck_lancamento_nao_zero"),)

    transacao_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transacao_razao.id"), index=True)
    conta_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conta_razao.id"), index=True)
    valor: Mapped[int]  # cêntimos; débito > 0, crédito < 0
