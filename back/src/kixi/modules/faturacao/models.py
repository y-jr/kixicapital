"""Taxa anual (RF-FAT-01, RF-FAT-02). Migrada na 0009, com o trigger `taxa_anual_proteger`:
o utilizador, o ano, os valores e o vencimento nunca mudam; o estado só avança; as
contagens de tentativas e falhas nunca descem; não se apaga."""

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId

ESTADOS_TAXA = ("pendente", "paga", "falhou", "em_atraso")


class TaxaAnual(ComId, ComDatas, Base):
    """Uma por utilizador e por ano (o ano do aniversário da primeira ativação).

    pendente → paga | falhou; falhou → falhou | paga | em_atraso; em_atraso → paga (cobrança
    manual, por fazer). `tentativas` é o número da última tentativa posta num lote;
    `falhas`, quantas o banco recusou. A instrução, a referência e a conta são as da última
    tentativa (para o comprovativo, RF-FAT-02)."""

    __tablename__ = "taxa_anual"
    __table_args__ = (
        UniqueConstraint("utilizador_id", "ano"),
        CheckConstraint("ano BETWEEN 2000 AND 2200", name="ano"),
        CheckConstraint("valor > 0 AND iva >= 0 AND iva < valor", name="valores"),
        CheckConstraint(
            "estado IN ('pendente', 'paga', 'falhou', 'em_atraso')", name="estado_valido"
        ),
        CheckConstraint("falhas >= 0 AND tentativas >= falhas", name="tentativas"),
        CheckConstraint(
            "(estado = 'pendente') = (falhas = 0 AND paga_em IS NULL)"
            " AND (estado = 'paga') = (paga_em IS NOT NULL)",
            name="estado_coerente",
        ),
        CheckConstraint(
            "(instrucao_id IS NULL) = (tentativas = 0)"
            " AND (instrucao_id IS NULL) = (referencia IS NULL)"
            " AND (instrucao_id IS NULL) = (conta_bancaria_id IS NULL)",
            name="instrucao_completa",
        ),
        CheckConstraint("estado <> 'paga' OR instrucao_id IS NOT NULL", name="paga_com_instrucao"),
    )

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"))
    ano: Mapped[int] = mapped_column(SmallInteger)
    valor: Mapped[int]  # cêntimos, com o IVA (parâmetro em vigor no vencimento)
    iva: Mapped[int]  # cêntimos, contido no valor
    vence_em: Mapped[date]  # o aniversário da primeira ativação nesse ano
    parametros_versao: Mapped[int]
    estado: Mapped[str] = mapped_column(String(20), default="pendente", index=True)
    tentativas: Mapped[int] = mapped_column(SmallInteger, default=0)
    falhas: Mapped[int] = mapped_column(SmallInteger, default=0)
    instrucao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instrucao.id"))
    referencia: Mapped[str | None] = mapped_column(String(35))
    conta_bancaria_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conta_bancaria.id"))
    paga_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
