import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Ciclo(ComId, ComDatas, Base):
    """Um mês da kixikila: quem recebe e em que datas (RF-ORD-02). Gerado com a ordem
    (S3); a cobrança e o pagamento (estados seguintes) são do S4."""

    __tablename__ = "ciclo"
    __table_args__ = (
        UniqueConstraint("kixikila_id", "numero"),
        UniqueConstraint("kixikila_id", "beneficiario_id"),
        CheckConstraint("numero BETWEEN 1 AND 12", name="numero"),
        CheckConstraint("data_instrucao < data_liquidacao", name="datas"),
        CheckConstraint(
            "estado IN ('agendado', 'em_cobranca', 'reconciliado', 'suspenso', 'pago',"
            " 'fechado', 'cancelado')",
            name="estado_valido",
        ),
    )

    kixikila_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kixikila.id"), index=True)
    numero: Mapped[int] = mapped_column(SmallInteger)
    data_instrucao: Mapped[date]  # D-5
    data_liquidacao: Mapped[date]  # D0 (já ajustada a dia útil)
    beneficiario_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("participacao.id"))
    # agendado | em_cobranca | reconciliado | suspenso | pago | fechado | cancelado
    estado: Mapped[str] = mapped_column(String(20), default="agendado")


class Contribuicao(ComId, ComDatas, Base):
    __tablename__ = "contribuicao"
    __table_args__ = (UniqueConstraint("ciclo_id", "participacao_id"),)

    ciclo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ciclo.id"))
    participacao_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("participacao.id"))
    valor: Mapped[int]
    estado: Mapped[str] = mapped_column(String(20), default="pendente")  # pendente|creditada|falha
    instrucao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instrucao.id"))


class Lote(ComId, ComDatas, Base):
    __tablename__ = "lote"

    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    tipo: Mapped[str] = mapped_column(String(20))  # contribuicoes|pagamentos|comissoes|taxas
    # gerado | aprovado | enviado | retorno_recebido | reconciliado | rejeitado
    estado: Mapped[str] = mapped_column(String(20), default="gerado")
    total: Mapped[int]
    registos: Mapped[int]
    gerado_por: Mapped[str] = mapped_column(String(60))  # job ou operador
    aprovado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Instrucao(ComId, ComDatas, Base):
    __tablename__ = "instrucao"

    lote_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lote.id"))
    tipo: Mapped[str] = mapped_column(String(20))  # debito | credito
    valor: Mapped[int]
    conta_bancaria_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conta_bancaria.id"))
    referencia: Mapped[str] = mapped_column(String(64), unique=True)  # chave de idempotência
    estado: Mapped[str] = mapped_column(String(20), default="pendente")


class FicheiroBancario(ComId, ComDatas, Base):
    __tablename__ = "ficheiro_bancario"

    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    lote_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lote.id"))
    direcao: Mapped[str] = mapped_column(String(10))  # envio | retorno
    nome: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)  # reimportação = no-op (TC-09)
    assinatura_valida: Mapped[bool]
    caminho_objeto: Mapped[str] = mapped_column(String(500))  # MinIO, retenção 10 anos


class Excecao(ComId, ComDatas, Base):
    __tablename__ = "excecao"

    tipo: Mapped[str] = mapped_column(String(40))
    ciclo_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ciclo.id"))
    contribuicao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contribuicao.id"))
    estado: Mapped[str] = mapped_column(String(20), default="aberta")
    responsavel_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    resolvida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
