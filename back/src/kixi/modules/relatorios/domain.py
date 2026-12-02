"""Regras puras dos relatórios (RF-BKO-05): períodos, faixas de idade e CSV.

Sem FastAPI, SQLAlchemy nem Redis. Os valores em dinheiro são sempre cêntimos inteiros
(regra 1): o CSV escreve-os como inteiros, numa coluna própria, e nunca como `float`.

**Formato do CSV** (para o Excel em português e para quem o importa):

- UTF-8 **com BOM** (`EF BB BF`): sem ele, o Excel em Windows lê o ficheiro como ANSI e
  estraga os acentos. Quem o ler por programa deve usar `utf-8-sig`;
- separador `;` (o Excel em pt usa a vírgula como separador decimal), aspas só quando
  precisas (RFC 4180), fim de linha `\\r\\n`;
- a primeira linha tem os títulos das colunas (com a unidade, ex.: "(cêntimos)");
- datas em ISO (`AAAA-MM-DD`), meses em `AAAA-MM`, vazios para valores em falta;
- injeção de fórmulas (CWE-1236, OWASP "CSV Injection"): um texto que comece por
  `=`, `+`, `-`, `@`, tabulação ou CR é prefixado com `'`. Os inteiros escrevem-se tal
  como são (são gerados pelo backend, não vêm do utilizador).
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Literal

Valor = int | str | None
TipoColuna = Literal["texto", "inteiro", "centimos", "data"]

BOM = "﻿"
SEPARADOR = ";"
_INICIOS_PERIGOSOS = ("=", "+", "-", "@", "\t", "\r")


class TipoRelatorio(StrEnum):
    VOLUME = "volume"
    COMISSAO_BANCO = "comissao-banco"
    KIXIKILAS_ATIVAS = "kixikilas-ativas"
    PARTICIPANTES = "participantes"
    EXCECOES = "excecoes"


@dataclass(frozen=True, slots=True)
class Coluna:
    chave: str
    titulo: str
    tipo: TipoColuna = "texto"


@dataclass(frozen=True, slots=True)
class Periodo:
    de: date  # dia 1 do primeiro mês
    ate: date  # último dia pedido (inclusive)

    def meses(self) -> list[date]:
        """O dia 1 de cada mês do período, do mais antigo para o mais recente."""
        return meses_entre(self.de, self.ate)


@dataclass(slots=True)
class Tabela:
    colunas: list[Coluna]
    linhas: list[dict[str, Valor]] = field(default_factory=list)


class PeriodoInvalido(ValueError):
    pass


def primeiro_do_mes(dia: date, meses_atras: int = 0) -> date:
    indice = dia.year * 12 + dia.month - 1 - meses_atras
    return date(indice // 12, indice % 12 + 1, 1)


def somar_anos(dia: date, anos: int) -> date:
    """O mesmo dia `anos` depois (29/2 passa a 28/2 num ano comum)."""
    try:
        return dia.replace(year=dia.year + anos)
    except ValueError:
        return dia.replace(year=dia.year + anos, day=28)


def meses_entre(de: date, ate: date) -> list[date]:
    if de > ate:
        return []
    inicio = de.year * 12 + de.month - 1
    fim = ate.year * 12 + ate.month - 1
    return [date(i // 12, i % 12 + 1, 1) for i in range(inicio, fim + 1)]


def periodo(
    de: date | None,
    ate: date | None,
    hoje: date,
    meses_por_omissao: int,
    meses_max: int,
    minimo: date,
    maximo: date,
) -> Periodo:
    """Os relatórios são mensais: `de` passa ao dia 1 do seu mês. Sem `ate`, hoje; sem
    `de`, os `meses_por_omissao` meses até `ate` (inclusive), nunca antes de `minimo`.
    B3 (revisão S6): as datas têm de estar em [`minimo`, `maximo`] (datas extremas, como
    9999-12-31, rebentavam as contas de datas)."""
    for dia in (de, ate):
        if dia is not None and not minimo <= dia <= maximo:
            raise PeriodoInvalido(
                f"as datas têm de estar entre {minimo.isoformat()} e {maximo.isoformat()}"
            )
    fim = ate or hoje
    inicio = (
        primeiro_do_mes(de)
        if de
        else max(primeiro_do_mes(fim, meses_por_omissao - 1), primeiro_do_mes(minimo))
    )
    if inicio > fim:
        raise PeriodoInvalido("a data de início é posterior à data de fim")
    if len(meses_entre(inicio, fim)) > meses_max:
        raise PeriodoInvalido(f"o período não pode ter mais de {meses_max} meses")
    return Periodo(inicio, fim)


def faixa_idade(dias: int, limites: tuple[int, ...]) -> str:
    """Ex.: com (1, 7, 30): "0-1 dias", "2-7 dias", "8-30 dias", "mais de 30 dias"."""
    anterior = 0
    for limite in limites:
        if dias <= limite:
            return f"{anterior}-{limite} dias"
        anterior = limite + 1
    return f"mais de {limites[-1]} dias" if limites else "todas"


def neutralizar(texto: str) -> str:
    """Um texto que o Excel leria como fórmula passa a texto (prefixo `'`)."""
    return f"'{texto}" if texto.startswith(_INICIOS_PERIGOSOS) else texto


def _celula(valor: Valor) -> str | int:
    if valor is None:
        return ""
    if isinstance(valor, bool):  # bool é int em Python; aqui não há booleanos de propósito
        raise TypeError("valor booleano num relatório")
    if isinstance(valor, int):
        return valor
    if not isinstance(valor, str):  # ex.: float — nunca em dinheiro (regra 1)
        raise TypeError(f"tipo de valor não suportado no CSV: {type(valor).__name__}")
    return neutralizar(valor)


def para_csv(tabela: Tabela) -> bytes:
    """O CSV da tabela, em bytes (UTF-8 com BOM, `;`, CRLF)."""
    saida = io.StringIO(newline="")
    escritor = csv.writer(saida, delimiter=SEPARADOR, lineterminator="\r\n")
    escritor.writerow([neutralizar(c.titulo) for c in tabela.colunas])
    for linha in tabela.linhas:
        escritor.writerow([_celula(linha.get(c.chave)) for c in tabela.colunas])
    return (BOM + saida.getvalue()).encode("utf-8")


@dataclass(frozen=True, slots=True)
class ExcecaoParaRelatorio:
    """O que o relatório de exceções precisa de cada uma (sem dados pessoais)."""

    tipo: str
    estado: str
    banco_id: str | None
    aberta_em: date
    resolvida_em: date | None = None


def contar_excecoes(
    excecoes: list[ExcecaoParaRelatorio], hoje: date, limites: tuple[int, ...]
) -> dict[tuple[str, str, str | None, str], int]:
    """(tipo, estado, banco, faixa de idade) -> n.º de exceções. A idade é o tempo em
    aberto: até hoje, ou até à resolução."""
    contagem: dict[tuple[str, str, str | None, str], int] = {}
    for e in excecoes:
        dias = max(((e.resolvida_em or hoje) - e.aberta_em).days, 0)
        chave = (e.tipo, e.estado, e.banco_id, faixa_idade(dias, limites))
        contagem[chave] = contagem.get(chave, 0) + 1
    return contagem
