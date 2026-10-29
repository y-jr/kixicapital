import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Utilizador(ComId, ComDatas, Base):
    __tablename__ = "utilizador"

    nome_completo: Mapped[str] = mapped_column(String(200))
    bi_cifrado: Mapped[bytes]            # cifrado por campo (RNF-07)
    bi_hash: Mapped[str] = mapped_column(String(64), unique=True)  # pesquisa sem decifrar
    nif_cifrado: Mapped[bytes]
    telefone: Mapped[str] = mapped_column(String(20), unique=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    hash_palavra_passe: Mapped[str] = mapped_column(String(200))
    totp_segredo_cifrado: Mapped[bytes | None]
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    tentativas_falhadas: Mapped[int] = mapped_column(default=0)
    termos_versao: Mapped[str] = mapped_column(String(20))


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
