import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Utilizador(ComId, ComDatas, Base):
    """Participante (RF-AUT-01). BI, NIF e segredo TOTP cifrados por campo (RNF-07); os
    `*_hash` são HMAC (`core/cifra.py`) para pesquisa e unicidade sem decifrar."""

    __tablename__ = "utilizador"

    nome_completo: Mapped[str] = mapped_column(String(200))
    data_nascimento: Mapped[date]
    bi_cifrado: Mapped[bytes]
    bi_hash: Mapped[str] = mapped_column(String(64), unique=True)
    nif_cifrado: Mapped[bytes]
    telefone: Mapped[str] = mapped_column(String(20), unique=True)  # +244XXXXXXXXX
    email: Mapped[str] = mapped_column(String(254), unique=True)  # minúsculas
    hash_palavra_passe: Mapped[str] = mapped_column(String(200))
    totp_segredo_cifrado: Mapped[bytes | None]
    # pendente (telefone por verificar) | ativo | suspenso
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    telefone_verificado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_verificado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tentativas_falhadas: Mapped[int] = mapped_column(default=0)
    bloqueado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # AUT-05
    # Consentimentos (RF-AUT-06): versão dos termos e data de cada um.
    termos_versao: Mapped[str] = mapped_column(String(20))
    termos_aceites_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consentimento_partilha_banco_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consentimento_debito_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ContaBancaria(ComId, ComDatas, Base):
    __tablename__ = "conta_bancaria"
    __table_args__ = (UniqueConstraint("banco_id", "numero_hash"),)

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"))
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    numero_cifrado: Mapped[bytes]
    numero_hash: Mapped[str] = mapped_column(String(64))
    principal: Mapped[bool] = mapped_column(default=True)


class Operador(ComId, ComDatas, Base):
    """Utilizador interno da Kixi (banco_id vazio) ou de um banco."""

    __tablename__ = "operador"

    nome: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    papel: Mapped[str] = mapped_column(String(30))
    banco_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("banco.id"))
    hash_palavra_passe: Mapped[str] = mapped_column(String(200))
    totp_segredo_cifrado: Mapped[bytes]  # 2FA obrigatório (RF-BKO-07)
    ativo: Mapped[bool] = mapped_column(default=True)
    tentativas_falhadas: Mapped[int] = mapped_column(default=0)
    bloqueado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Sessao(ComId, ComDatas, Base):
    """Refresh token com rotação (RNF-08). Guarda-se só o hash do token (alta entropia,
    SHA-256 chega). Cada renovação revoga o anterior e cria um novo na mesma família; usar
    um token já revogado revoga a família inteira (deteção de reutilização)."""

    __tablename__ = "sessao"
    __table_args__ = (
        CheckConstraint("(utilizador_id IS NULL) <> (operador_id IS NULL)", name="um_sujeito"),
    )

    utilizador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("utilizador.id"), index=True)
    operador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"), index=True)
    familia_id: Mapped[uuid.UUID] = mapped_column(index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revogada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
