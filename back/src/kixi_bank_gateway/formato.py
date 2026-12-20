"""Formato dos ficheiros trocados com o banco (RF-BAN-01/03).

O resto do gateway só conhece `Lote`/`Retorno` e a interface `Formato`. Mudar de formato é
acrescentar outra implementação (como o ISO 20022 em `formato_iso20022.py`) e indicá-la na
configuração do banco (`GATEWAY_BANCO_<B>_FORMATO`); nada mais muda.

Formato `csv-v1` (alternativa da questão 2 da secção 16: CSV com cabeçalho e trailer).
UTF-8 sem BOM, separador `;`, sem aspas, fim de linha `\\n` (aceita-se `\\r\\n`).

Lote (Kixi → banco):

    #KIXI;versao=1;banco=BAI;lote=<uuid>;tipo=contribuicoes;data=2026-12-04;registos=2;total=50000000
    referencia;tipo;conta;valor
    KXAB12C3;debito;004000001234567890123;25000000
    KXAB12C4;debito;004000009876543210987;25000000
    #FIM;registos=2;total=50000000

Retorno (banco → Kixi):

    #KIXI;versao=1;banco=BAI;lote=<uuid>;tipo=contribuicoes;data=2026-12-04;registos=2;total=50000000
    referencia;estado;valor;motivo
    KXAB12C3;executado;25000000;
    KXAB12C4;recusado;25000000;SALDO
    #FIM;registos=2;total=50000000

Extrato da conta FLG (banco de custódia → Kixi, contrato v1.1, `importar_extrato`):

    #KIXI;versao=1;banco=BAI;tipo=extrato;data=2026-12-04;saldo_inicial=0;saldo_final=35000000;registos=2
    referencia;valor
    KXAB12C3;25000000
    KXPAG001;-148500000
    #FIM;registos=2;saldo_final=35000000

- No extrato, `saldo_inicial + Σ valores = saldo_final` e o n.º de registos têm de bater; um
  extrato sem movimentos (`registos=0`) é válido. Valores com sinal, em cêntimos.
- `total` é a soma dos valores de TODAS as linhas (executadas e recusadas), em cêntimos
  (a confirmar com o banco piloto).
- Qualquer divergência (versão, banco, tipo, contagem, total, referência repetida, linha mal
  formada) rejeita o ficheiro inteiro com `FicheiroInvalido(codigo)` (RF-BAN-03, TC-10).
- Os códigos de erro são curtos e nunca levam dados do ficheiro (n.º de conta) — vão para logs e
  para a fila.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

VERSAO_FORMATO = 1

TIPOS_LOTE = frozenset({"contribuicoes", "pagamentos", "comissoes", "receita"})
TIPOS_INSTRUCAO = frozenset({"debito", "credito"})
ESTADOS_RETORNO = frozenset({"executado", "recusado"})

# Até 35 caracteres [A-Z0-9]: cabe no EndToEndId da ISO 20022 (contrato da fila).
RE_REFERENCIA = re.compile(r"[A-Z0-9]{1,35}")
RE_LOTE_ID = re.compile(r"[0-9A-Za-z-]{1,64}")
RE_BANCO = re.compile(r"[A-Z0-9]{2,10}")
RE_CONTA = re.compile(r"[0-9A-Z]{1,34}")  # n.º de conta ou IBAN (AO06 + 21 dígitos)
RE_MOTIVO = re.compile(r"[A-Za-z0-9_.-]{1,35}")
RE_VALOR = re.compile(r"[1-9][0-9]{0,14}")  # cêntimos, > 0, sem zeros à esquerda
RE_INTEIRO = re.compile(r"0|[1-9][0-9]{0,17}")
RE_DATA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
RE_VALOR_COM_SINAL = re.compile(r"-?[1-9][0-9]{0,14}")
RE_SALDO = re.compile(r"0|-?[1-9][0-9]{0,17}")
TIPO_EXTRATO = "extrato"

_PREFIXO_CONTROLO = "#KIXI;"
_PREFIXO_TRAILER = "#FIM;"
CHAVES_CONTROLO = ("versao", "banco", "lote", "tipo", "data", "registos", "total")
CHAVES_TRAILER = ("registos", "total")
COLUNAS_LOTE = ("referencia", "tipo", "conta", "valor")
COLUNAS_RETORNO = ("referencia", "estado", "valor", "motivo")
CHAVES_EXTRATO = ("versao", "banco", "tipo", "data", "saldo_inicial", "saldo_final", "registos")
CHAVES_TRAILER_EXTRATO = ("registos", "saldo_final")
COLUNAS_EXTRATO = ("referencia", "valor")


class CodigoErro(StrEnum):
    """Códigos curtos de rejeição (vão para a fila e para os logs; sem dados pessoais)."""

    CODIFICACAO = "codificacao"
    CONTROLO_EM_FALTA = "controlo_em_falta"
    CONTROLO_MAL_FORMADO = "controlo_mal_formado"
    VERSAO_NAO_SUPORTADA = "versao_nao_suportada"
    BANCO_DIVERGENTE = "banco_divergente"
    BANCO_INVALIDO = "banco_invalido"
    LOTE_INVALIDO = "lote_invalido"
    TIPO_LOTE_INVALIDO = "tipo_lote_invalido"
    DATA_INVALIDA = "data_invalida"
    COLUNAS_INVALIDAS = "colunas_invalidas"
    LINHA_MAL_FORMADA = "linha_mal_formada"
    REFERENCIA_INVALIDA = "referencia_invalida"
    REFERENCIA_DUPLICADA = "referencia_duplicada"
    TIPO_INVALIDO = "tipo_invalido"
    CONTA_INVALIDA = "conta_invalida"
    ESTADO_INVALIDO = "estado_invalido"
    VALOR_INVALIDO = "valor_invalido"
    MOTIVO_INVALIDO = "motivo_invalido"
    SEM_REGISTOS = "sem_registos"
    TRAILER_EM_FALTA = "trailer_em_falta"
    TRAILER_DIVERGENTE = "trailer_divergente"
    REGISTOS_DIVERGENTE = "registos_divergente"
    TOTAL_DIVERGENTE = "total_divergente"
    SALDO_DIVERGENTE = "saldo_divergente"
    # ISO 20022 (formato_iso20022.py)
    XML_MAL_FORMADO = "xml_mal_formado"  # não é XML, ou traz DTD/entidades
    MENSAGEM_DESCONHECIDA = "mensagem_desconhecida"  # outra mensagem ou outra versão
    ESQUEMA_INVALIDO = "esquema_invalido"  # não cumpre o XSD oficial
    MOEDA_INVALIDA = "moeda_invalida"
    CONTA_DIVERGENTE = "conta_divergente"  # extrato de outra conta que não a FLG
    ERRO_LEITURA = "erro_leitura"  # falha inesperada a ler o ficheiro (servico.avaliar_recebido)
    # Camada PGP e transporte (usados por pgp.py e servico.py)
    DECIFRAGEM_FALHOU = "decifragem_falhou"
    ASSINATURA_INVALIDA = "assinatura_invalida"
    FICHEIRO_GRANDE = "ficheiro_grande"


class FicheiroInvalido(ValueError):
    """O ficheiro é rejeitado inteiro (RF-BAN-03, TC-10). `str(exc)` é o código curto."""

    def __init__(self, codigo: CodigoErro) -> None:
        super().__init__(codigo.value)
        self.codigo = codigo


class LoteInvalido(ValueError):
    """O lote pedido pelo backend não pode gerar um ficheiro (o gateway responde `ok: false`)."""

    def __init__(self, codigo: CodigoErro | str) -> None:
        super().__init__(str(codigo))
        self.codigo = str(codigo)


@dataclass(frozen=True, slots=True)
class RegistoInstrucao:
    referencia: str  # chave de idempotência; o banco devolve-a no retorno
    tipo: str  # debito | credito
    conta: str
    valor: int  # cêntimos

    def __repr__(self) -> str:  # o n.º de conta nunca aparece em logs nem em tracebacks
        return f"RegistoInstrucao({self.referencia!r}, {self.tipo!r}, conta=***, {self.valor})"


@dataclass(frozen=True, slots=True)
class RegistoRetorno:
    referencia: str
    estado: str  # executado | recusado
    valor: int
    motivo: str = ""


@dataclass(frozen=True, slots=True)
class Lote:
    lote_id: str
    banco: str
    tipo: str
    data: date
    registos: tuple[RegistoInstrucao, ...]

    @property
    def total(self) -> int:
        return sum(r.valor for r in self.registos)


@dataclass(frozen=True, slots=True)
class Retorno:
    lote_id: str
    banco: str
    tipo: str
    data: date
    registos: tuple[RegistoRetorno, ...]

    @property
    def total(self) -> int:
        return sum(r.valor for r in self.registos)


@dataclass(frozen=True, slots=True)
class Movimento:
    referencia: str
    valor: int  # cêntimos, com sinal: + entra no FLG, − sai


@dataclass(frozen=True, slots=True)
class Extrato:
    banco: str
    data: date
    saldo_inicial: int
    saldo_final: int
    movimentos: tuple[Movimento, ...]


class Formato(Protocol):
    """Formato de um banco. O gateway não conhece mais nada do ficheiro em claro."""

    identificador: str  # "csv-v1", "iso20022-v1", …
    extensao: str  # antes de ".pgp"

    def gerar_lote(self, lote: Lote) -> bytes:
        """Gera o ficheiro do lote; `LoteInvalido` se o lote não cumprir o esquema."""
        ...

    def ler_retorno(self, conteudo: bytes, banco_esperado: str) -> Retorno:
        """Valida o retorno inteiro; `FicheiroInvalido(codigo)` à primeira divergência."""
        ...

    def lote_do_retorno(self, conteudo: bytes) -> str | None:
        """Melhor esforço: o id do lote no cabeçalho, mesmo num ficheiro inválido."""
        ...

    def e_extrato(self, conteudo: bytes) -> bool:
        """O ficheiro (já decifrado e verificado) declara-se extrato da conta FLG."""
        ...

    def ler_extrato(self, conteudo: bytes, banco_esperado: str) -> Extrato:
        """Valida o extrato inteiro; `FicheiroInvalido(codigo)` à primeira divergência."""
        ...


def validar_lote(lote: Lote) -> None:
    """Esquema do lote antes de gerar o ficheiro (o mesmo que o banco vai validar)."""
    if not RE_BANCO.fullmatch(lote.banco):
        raise LoteInvalido(CodigoErro.BANCO_INVALIDO)
    if not RE_LOTE_ID.fullmatch(lote.lote_id):
        raise LoteInvalido(CodigoErro.LOTE_INVALIDO)
    if lote.tipo not in TIPOS_LOTE:
        raise LoteInvalido(CodigoErro.TIPO_LOTE_INVALIDO)
    if not lote.registos:
        raise LoteInvalido(CodigoErro.SEM_REGISTOS)
    vistas: set[str] = set()
    for r in lote.registos:
        if not RE_REFERENCIA.fullmatch(r.referencia):
            raise LoteInvalido(CodigoErro.REFERENCIA_INVALIDA)
        if r.referencia in vistas:
            raise LoteInvalido(CodigoErro.REFERENCIA_DUPLICADA)
        vistas.add(r.referencia)
        if r.tipo not in TIPOS_INSTRUCAO:
            raise LoteInvalido(CodigoErro.TIPO_INVALIDO)
        if not RE_CONTA.fullmatch(r.conta):
            raise LoteInvalido(CodigoErro.CONTA_INVALIDA)
        if type(r.valor) is not int or not RE_VALOR.fullmatch(str(r.valor)):
            raise LoteInvalido(CodigoErro.VALOR_INVALIDO)


@dataclass(frozen=True, slots=True)
class _Controlo:
    banco: str
    lote_id: str
    tipo: str
    data: date
    registos: int
    total: int


def _campos(linha: str, prefixo: str, chaves: tuple[str, ...]) -> dict[str, str]:
    """`#X;a=1;b=2` → {a: 1, b: 2}, com as chaves exatas e pela ordem indicada."""
    pares = [p.split("=", 1) for p in linha[len(prefixo) :].split(";")]
    if any(len(p) != 2 or not p[1] for p in pares):
        raise ValueError
    if tuple(p[0] for p in pares) != chaves:
        raise ValueError
    return dict(pares)


def _inteiro(valor: str) -> int:
    if not RE_INTEIRO.fullmatch(valor):
        raise ValueError
    return int(valor)


class FormatoCsvV1:
    """CSV com linha de controlo e trailer (versão 1)."""

    identificador = "csv-v1"
    extensao = ".csv"

    # --- Kixi → banco -------------------------------------------------------------------------

    def gerar_lote(self, lote: Lote) -> bytes:
        validar_lote(lote)
        linhas = [
            self._linha_controlo(
                lote.banco, lote.lote_id, lote.tipo, lote.data, len(lote.registos), lote.total
            ),
            ";".join(COLUNAS_LOTE),
        ]
        linhas += [f"{r.referencia};{r.tipo};{r.conta};{r.valor}" for r in lote.registos]
        linhas.append(f"{_PREFIXO_TRAILER}registos={len(lote.registos)};total={lote.total}")
        return ("\n".join(linhas) + "\n").encode("utf-8")

    def ler_lote(self, conteudo: bytes, banco_esperado: str) -> Lote:
        """Lado do banco (simulador e testes): valida o lote como o banco o faria."""
        controlo, linhas = self._ler(conteudo, banco_esperado, COLUNAS_LOTE)
        registos = []
        for referencia, tipo, conta, valor in linhas:
            if tipo not in TIPOS_INSTRUCAO:
                raise FicheiroInvalido(CodigoErro.TIPO_INVALIDO)
            if not RE_CONTA.fullmatch(conta):
                raise FicheiroInvalido(CodigoErro.CONTA_INVALIDA)
            registos.append(RegistoInstrucao(referencia, tipo, conta, int(valor)))
        return Lote(controlo.lote_id, controlo.banco, controlo.tipo, controlo.data, tuple(registos))

    # --- banco → Kixi -------------------------------------------------------------------------

    def gerar_retorno(self, retorno: Retorno) -> bytes:
        """Lado do banco (simulador e testes)."""
        linhas = [
            self._linha_controlo(
                retorno.banco,
                retorno.lote_id,
                retorno.tipo,
                retorno.data,
                len(retorno.registos),
                retorno.total,
            ),
            ";".join(COLUNAS_RETORNO),
        ]
        linhas += [f"{r.referencia};{r.estado};{r.valor};{r.motivo}" for r in retorno.registos]
        linhas.append(f"{_PREFIXO_TRAILER}registos={len(retorno.registos)};total={retorno.total}")
        return ("\n".join(linhas) + "\n").encode("utf-8")

    def ler_retorno(self, conteudo: bytes, banco_esperado: str) -> Retorno:
        controlo, linhas = self._ler(conteudo, banco_esperado, COLUNAS_RETORNO)
        registos = []
        for referencia, estado, valor, motivo in linhas:
            if estado not in ESTADOS_RETORNO:
                raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
            # Recusado exige motivo; executado não leva motivo.  # a confirmar com o banco
            if (estado == "recusado") != bool(motivo) or (
                motivo and not RE_MOTIVO.fullmatch(motivo)
            ):
                raise FicheiroInvalido(CodigoErro.MOTIVO_INVALIDO)
            registos.append(RegistoRetorno(referencia, estado, int(valor), motivo))
        return Retorno(
            controlo.lote_id, controlo.banco, controlo.tipo, controlo.data, tuple(registos)
        )

    def lote_do_retorno(self, conteudo: bytes) -> str | None:
        try:
            primeira = conteudo.split(b"\n", 1)[0].decode("utf-8").rstrip("\r")
            lote = _campos(primeira, _PREFIXO_CONTROLO, CHAVES_CONTROLO)["lote"]
        except (UnicodeDecodeError, ValueError, KeyError):
            return None
        return lote if RE_LOTE_ID.fullmatch(lote) else None

    # --- extrato da conta FLG (banco de custódia → Kixi) ----------------------------------------

    def e_extrato(self, conteudo: bytes) -> bool:
        primeira = conteudo.split(b"\n", 1)[0].rstrip(b"\r")
        return primeira.startswith(_PREFIXO_CONTROLO.encode()) and (
            f";tipo={TIPO_EXTRATO};".encode() in primeira + b";"
        )

    def gerar_extrato(self, extrato: Extrato) -> bytes:
        """Lado do banco (simulador e testes)."""
        n = len(extrato.movimentos)
        linhas = [
            f"{_PREFIXO_CONTROLO}versao={VERSAO_FORMATO};banco={extrato.banco};"
            f"tipo={TIPO_EXTRATO};data={extrato.data.isoformat()};"
            f"saldo_inicial={extrato.saldo_inicial};saldo_final={extrato.saldo_final};"
            f"registos={n}",
            ";".join(COLUNAS_EXTRATO),
            *(f"{m.referencia};{m.valor}" for m in extrato.movimentos),
            f"{_PREFIXO_TRAILER}registos={n};saldo_final={extrato.saldo_final}",
        ]
        return ("\n".join(linhas) + "\n").encode("utf-8")

    def ler_extrato(self, conteudo: bytes, banco_esperado: str) -> Extrato:
        linhas = self._linhas(conteudo)
        if not linhas or not linhas[0].startswith(_PREFIXO_CONTROLO):
            raise FicheiroInvalido(CodigoErro.CONTROLO_EM_FALTA)
        try:
            campos = _campos(linhas[0], _PREFIXO_CONTROLO, CHAVES_EXTRATO)
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO) from exc
        if campos["versao"] != str(VERSAO_FORMATO):
            raise FicheiroInvalido(CodigoErro.VERSAO_NAO_SUPORTADA)
        if campos["banco"] != banco_esperado:
            raise FicheiroInvalido(CodigoErro.BANCO_DIVERGENTE)
        if campos["tipo"] != TIPO_EXTRATO:
            raise FicheiroInvalido(CodigoErro.TIPO_LOTE_INVALIDO)
        data = self._data(campos["data"])
        if not (
            RE_SALDO.fullmatch(campos["saldo_inicial"])
            and RE_SALDO.fullmatch(campos["saldo_final"])
        ):
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO)
        try:
            registos = _inteiro(campos["registos"])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO) from exc
        saldo_inicial, saldo_final = int(campos["saldo_inicial"]), int(campos["saldo_final"])

        if len(linhas) < 2 or linhas[1] != ";".join(COLUNAS_EXTRATO):
            raise FicheiroInvalido(CodigoErro.COLUNAS_INVALIDAS)
        if len(linhas) < 3 or not linhas[-1].startswith(_PREFIXO_TRAILER):
            raise FicheiroInvalido(CodigoErro.TRAILER_EM_FALTA)
        try:
            trailer = _campos(linhas[-1], _PREFIXO_TRAILER, CHAVES_TRAILER_EXTRATO)
            if not RE_SALDO.fullmatch(trailer["saldo_final"]):
                raise ValueError
            trailer_registos = _inteiro(trailer["registos"])
            trailer_saldo = int(trailer["saldo_final"])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.TRAILER_DIVERGENTE) from exc

        movimentos = []
        vistas: set[str] = set()
        for linha in linhas[2:-1]:
            campos_linha = linha.split(";")
            if len(campos_linha) != len(COLUNAS_EXTRATO):
                raise FicheiroInvalido(CodigoErro.LINHA_MAL_FORMADA)
            referencia, valor = campos_linha
            if not RE_REFERENCIA.fullmatch(referencia):
                raise FicheiroInvalido(CodigoErro.REFERENCIA_INVALIDA)
            if referencia in vistas:  # a confirmar: um estorno do banco traz outra referência?
                raise FicheiroInvalido(CodigoErro.REFERENCIA_DUPLICADA)
            vistas.add(referencia)
            if not RE_VALOR_COM_SINAL.fullmatch(valor):
                raise FicheiroInvalido(CodigoErro.VALOR_INVALIDO)
            movimentos.append(Movimento(referencia, int(valor)))

        if registos != len(movimentos):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if saldo_inicial + sum(m.valor for m in movimentos) != saldo_final:
            raise FicheiroInvalido(CodigoErro.SALDO_DIVERGENTE)
        if (trailer_registos, trailer_saldo) != (registos, saldo_final):
            raise FicheiroInvalido(CodigoErro.TRAILER_DIVERGENTE)
        return Extrato(campos["banco"], data, saldo_inicial, saldo_final, tuple(movimentos))

    # --- comum --------------------------------------------------------------------------------

    @staticmethod
    def _linhas(conteudo: bytes) -> list[str]:
        if conteudo.startswith(b"\xef\xbb\xbf"):
            raise FicheiroInvalido(CodigoErro.CODIFICACAO)
        try:
            texto = conteudo.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FicheiroInvalido(CodigoErro.CODIFICACAO) from exc
        linhas = texto.split("\n")
        if linhas and linhas[-1] == "":
            linhas.pop()  # o ficheiro acaba em fim de linha
        return [linha.removesuffix("\r") for linha in linhas]

    @staticmethod
    def _data(texto: str) -> date:
        try:
            if not RE_DATA.fullmatch(texto):
                raise ValueError
            return date.fromisoformat(texto)
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.DATA_INVALIDA) from exc

    @staticmethod
    def _linha_controlo(
        banco: str, lote_id: str, tipo: str, data: date, registos: int, total: int
    ) -> str:
        return (
            f"{_PREFIXO_CONTROLO}versao={VERSAO_FORMATO};banco={banco};lote={lote_id};"
            f"tipo={tipo};data={data.isoformat()};registos={registos};total={total}"
        )

    def _ler(
        self, conteudo: bytes, banco_esperado: str, colunas: tuple[str, ...]
    ) -> tuple[_Controlo, list[list[str]]]:
        linhas = self._linhas(conteudo)
        if not linhas or not linhas[0].startswith(_PREFIXO_CONTROLO):
            raise FicheiroInvalido(CodigoErro.CONTROLO_EM_FALTA)
        controlo = self._controlo(linhas[0], banco_esperado)

        if len(linhas) < 2 or linhas[1] != ";".join(colunas):
            raise FicheiroInvalido(CodigoErro.COLUNAS_INVALIDAS)
        if len(linhas) < 3 or not linhas[-1].startswith(_PREFIXO_TRAILER):
            raise FicheiroInvalido(CodigoErro.TRAILER_EM_FALTA)
        try:
            trailer = _campos(linhas[-1], _PREFIXO_TRAILER, CHAVES_TRAILER)
            trailer_registos = _inteiro(trailer["registos"])
            trailer_total = _inteiro(trailer["total"])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.TRAILER_DIVERGENTE) from exc

        corpo = linhas[2:-1]
        if not corpo:
            raise FicheiroInvalido(CodigoErro.SEM_REGISTOS)
        registos: list[list[str]] = []
        vistas: set[str] = set()
        for linha in corpo:
            campos = linha.split(";")
            if len(campos) != len(colunas):
                raise FicheiroInvalido(CodigoErro.LINHA_MAL_FORMADA)
            referencia = campos[0]
            valor = campos[colunas.index("valor")]
            if not RE_REFERENCIA.fullmatch(referencia):
                raise FicheiroInvalido(CodigoErro.REFERENCIA_INVALIDA)
            if referencia in vistas:
                raise FicheiroInvalido(CodigoErro.REFERENCIA_DUPLICADA)
            vistas.add(referencia)
            if not RE_VALOR.fullmatch(valor):
                raise FicheiroInvalido(CodigoErro.VALOR_INVALIDO)
            registos.append(campos)

        total = sum(int(c[colunas.index("valor")]) for c in registos)
        if controlo.registos != len(registos):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if controlo.total != total:
            raise FicheiroInvalido(CodigoErro.TOTAL_DIVERGENTE)
        if (trailer_registos, trailer_total) != (controlo.registos, controlo.total):
            raise FicheiroInvalido(CodigoErro.TRAILER_DIVERGENTE)
        return controlo, registos

    @staticmethod
    def _controlo(linha: str, banco_esperado: str) -> _Controlo:
        try:
            campos = _campos(linha, _PREFIXO_CONTROLO, CHAVES_CONTROLO)
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO) from exc
        if campos["versao"] != str(VERSAO_FORMATO):
            raise FicheiroInvalido(CodigoErro.VERSAO_NAO_SUPORTADA)
        if campos["banco"] != banco_esperado:
            raise FicheiroInvalido(CodigoErro.BANCO_DIVERGENTE)
        if not RE_LOTE_ID.fullmatch(campos["lote"]):
            raise FicheiroInvalido(CodigoErro.LOTE_INVALIDO)
        if campos["tipo"] not in TIPOS_LOTE:
            raise FicheiroInvalido(CodigoErro.TIPO_LOTE_INVALIDO)
        try:
            if not RE_DATA.fullmatch(campos["data"]):
                raise ValueError
            data = date.fromisoformat(campos["data"])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.DATA_INVALIDA) from exc
        try:
            registos = _inteiro(campos["registos"])
            total = _inteiro(campos["total"])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO) from exc
        return _Controlo(campos["banco"], campos["lote"], campos["tipo"], data, registos, total)


CSV_V1 = FormatoCsvV1()

ISO20022_V1 = "iso20022-v1"

# Formatos disponíveis por identificador (configuração `GATEWAY_BANCO_<B>_FORMATO`).
# O ISO 20022 precisa da conta FLG do banco, por isso cria-se por banco (`criar_formato`).
FORMATOS: frozenset[str] = frozenset({CSV_V1.identificador, ISO20022_V1})


def criar_formato(
    identificador: str, *, conta_flg: str | None = None, bic: str | None = None
) -> Formato:
    """O formato de um banco. `conta_flg` (e `bic`, opcional) só se usam no ISO 20022."""
    if identificador == CSV_V1.identificador:
        return CSV_V1
    if identificador == ISO20022_V1:
        from .formato_iso20022 import FormatoIso20022  # import tardio: xmlschema só se usado

        if not conta_flg:
            raise ValueError("o formato iso20022-v1 precisa da conta FLG")
        return FormatoIso20022(conta_flg=conta_flg, bic=bic)
    raise ValueError(f"formato desconhecido: {identificador}")


def obter_formato(identificador: str) -> Formato:
    """Formatos sem configuração por banco (hoje só o csv-v1)."""
    if identificador != CSV_V1.identificador:
        raise ValueError(f"formato desconhecido ou com configuração por banco: {identificador}")
    return CSV_V1


def nome_ficheiro_lote(lote: Lote, formato: Formato) -> str:
    """`KIXI_BAI_contribuicoes_20261204_<lote>.csv.pgp` (contrato da fila)."""
    return f"KIXI_{lote.banco}_{lote.tipo}_{lote.data:%Y%m%d}_{lote.lote_id}{formato.extensao}.pgp"


# Atalhos para o formato atual (csv-v1).
def gerar_ficheiro(lote: Lote) -> bytes:
    return CSV_V1.gerar_lote(lote)


def ler_retorno(conteudo: bytes, banco_esperado: str) -> Retorno:
    return CSV_V1.ler_retorno(conteudo, banco_esperado)


def sha256(conteudo: bytes) -> str:
    """Identifica o ficheiro: reimportar o mesmo conteúdo não tem efeito (TC-09)."""
    return hashlib.sha256(conteudo).hexdigest()
