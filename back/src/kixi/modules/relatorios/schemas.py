"""Contrato JSON de `GET /admin/relatorios/{tipo}` (RF-BKO-05).

Genérico para os cinco tipos: a lista de colunas diz a chave, o título e o tipo de cada
valor (`texto`, `inteiro`, `centimos` — cêntimos de Kz, inteiro — ou `data`, ISO), e cada
linha é um objeto com essas chaves. O CSV tem as mesmas colunas, pela mesma ordem.
"""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class ColunaRelatorio(BaseModel):
    chave: str
    titulo: str
    tipo: Literal["texto", "inteiro", "centimos", "data"]


class FiltrosRelatorio(BaseModel):
    de: date | None  # o dia 1 do primeiro mês; None num retrato de agora
    ate: date | None
    banco: uuid.UUID | None


class RelatorioResposta(BaseModel):
    tipo: str
    gerado_em: datetime
    filtros: FiltrosRelatorio
    colunas: list[ColunaRelatorio]
    linhas: list[dict[str, int | str | None]]
