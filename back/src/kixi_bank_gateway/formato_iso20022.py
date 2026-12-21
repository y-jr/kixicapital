"""Formato ISO 20022 (`iso20022-v1`), o preferido na questão 2 da secção 16.

Mensagens (versões e SHA-256 dos XSD em `xsd/LEIA-ME.md`; a confirmar com o banco piloto):

- pain.008.001.08 (débitos diretos) para o lote `contribuicoes` (registos `debito`);
- pain.001.001.09 (transferências) para `pagamentos`, `comissoes` e `receita` (registos `credito`);
- pain.002.001.10 (relatório de estado) para o retorno: uma linha por instrução, `ACSC` =
  executado, `RJCT` = recusado com o código do motivo (por exemplo `AM04`, saldo insuficiente);
- camt.053.001.08 (extrato de conta) para o extrato da conta FLG (contrato v1.1).

O retorno é o pain.002 e não o camt.054: o pain.002 é a mensagem que diz, instrução a instrução,
se foi executada ou recusada e porquê, e devolve o id do lote; o camt.054 só avisa os movimentos
lançados. Se o banco só enviar camt.054, acrescenta-se aqui a leitura (a confirmar).

Correspondência com o contrato da fila (e com o csv-v1):

| Contrato / csv-v1   | ISO 20022                                                              |
| ------------------- | ---------------------------------------------------------------------- |
| `lote_id` (uuid)    | GrpHdr/MsgId = uuid sem hífens (o MsgId tem até 35); volta em OrgnlMsgId |
| `tipo` do lote      | PmtInf/PmtInfId; volta em OrgnlPmtInfId                                |
| `data`              | ReqdColltnDt (pain.008) ou ReqdExctnDt/Dt (pain.001)                    |
| `registos`, `total` | NbOfTxs e CtrlSum; no retorno, OrgnlNbOfTxs e OrgnlCtrlSum obrigatórios |
| `referencia`        | EndToEndId; volta em OrgnlEndToEndId e, no extrato, em Refs/EndToEndId  |
| `conta`             | DbtrAcct / CdtrAcct: IBAN se tiver a forma de um IBAN, senão Othr/Id    |
| `valor` (cêntimos)  | InstdAmt com Ccy="AOA" e 2 casas decimais                               |
| `banco`             | Agente: BICFI se configurado, senão Othr/Id com o código do banco       |

O FLG está no próprio banco (o piloto é o banco de custódia, questão 3): é o credor do pain.008 e
o devedor do pain.001, com o mesmo agente. Com um segundo banco é preciso indicar o agente do FLG.

Leitura (banco → Kixi), por esta ordem; o ficheiro é rejeitado inteiro à primeira falha
(RF-BAN-03, TC-10), com códigos curtos e sem dados do ficheiro:

1. XML lido com `defusedxml`, sem DTD, entidades nem referências externas (`xml_mal_formado`);
2. a raiz tem de ser o Document da mensagem e da versão esperadas (`mensagem_desconhecida`);
3. validação contra o XSD oficial, já carregado e sem rede (`esquema_invalido`);
4. regras do contrato: contagens, totais, moeda, referências, estados.

Não vão no ficheiro, a confirmar com o banco piloto:
- os nomes dos participantes (Dbtr e Cdtr vão sem nome; o XSD permite);
- a referência do mandato (MndtRltdInf), que o contrato da fila não traz;
- o tipo de sequência (SeqTp) e o instrumento local (LclInstrm) do débito direto.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path

# Só para CONSTRUIR XML; toda a leitura passa pelo defusedxml (abaixo).
from xml.etree.ElementTree import Element, SubElement, tostring  # nosec B405

import xmlschema
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as XmlSeguro

from .formato import (
    RE_CONTA,
    RE_MOTIVO,
    RE_REFERENCIA,
    TIPOS_LOTE,
    CodigoErro,
    Extrato,
    FicheiroInvalido,
    Lote,
    LoteInvalido,
    Movimento,
    RegistoInstrucao,
    RegistoRetorno,
    Retorno,
    validar_lote,
)

PAIN_008 = "pain.008.001.08"
PAIN_001 = "pain.001.001.09"
PAIN_002 = "pain.002.001.10"
CAMT_053 = "camt.053.001.08"

MOEDA = "AOA"
NOME_KIXI = "KIXI CAPITAL"
ID_KIXI = "KIXI"  # a confirmar: identificador da Kixi junto do banco (NIF?)
PASTA_XSD = Path(__file__).resolve().with_name("xsd")
MENSAGENS = (PAIN_008, PAIN_001, PAIN_002, CAMT_053)

# Limites antes de qualquer validação (revisão de segurança, A1 e M1). Um retorno de 20.000
# instruções tem ~3,5 MB e 7 níveis; as mensagens usadas não passam de ~15 níveis.
TAMANHO_MAX_XML = 32 * 1024 * 1024  # a confirmar com o volume do banco piloto
PROFUNDIDADE_MAX = 32
# Dados suplementares (xs:any): a Kixi não os usa e o XSD não os valida; rejeitam-se.
ELEMENTOS_RECUSADOS = frozenset({"SplmtryData"})

# Mensagem e tipo de registo de cada tipo de lote (o backend nunca mistura débitos e créditos).
MENSAGEM_DO_LOTE = {
    "contribuicoes": (PAIN_008, "debito"),
    "pagamentos": (PAIN_001, "credito"),
    "comissoes": (PAIN_001, "credito"),
    "receita": (PAIN_001, "credito"),
}
ESTADOS = {"ACSC": "executado", "RJCT": "recusado"}  # a confirmar: ACCC/ACSP como executado?

RE_IBAN = re.compile(r"[A-Z]{2}[0-9]{2}[A-Za-z0-9]{1,30}")
RE_BIC = re.compile(r"[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?")
RE_MONTANTE = re.compile(r"(0|[1-9][0-9]{0,14})(?:\.([0-9]{1,17}))?")
RE_MSG_ID = re.compile(r"[0-9a-fA-F]{32}")


def _ns(mensagem: str) -> str:
    return f"urn:iso:std:iso:20022:tech:xsd:{mensagem}"


@cache
def esquema(mensagem: str) -> xmlschema.XMLSchema:
    """O XSD oficial, carregado uma vez, só da pasta `xsd/` (sem rede nem outros ficheiros)."""
    return xmlschema.XMLSchema(
        str(PASTA_XSD / f"{mensagem}.xsd"),
        allow="sandbox",
        defuse="always",
        base_url=str(PASTA_XSD),
    )


def _cumpre_xsd(mensagem: str, raiz: Element) -> bool:
    """Sem dicas de localização (nunca vai buscar outro XSD); qualquer falha conta como inválido."""
    try:
        return bool(
            esquema(mensagem).is_valid(raiz, use_location_hints=False, max_depth=PROFUNDIDADE_MAX)
        )
    except Exception:
        return False


# --- montantes ---------------------------------------------------------------------------------


def _montante(centimos: int) -> str:
    return f"{centimos // 100}.{centimos % 100:02d}"


def _centimos(texto: str | None, codigo: CodigoErro = CodigoErro.VALOR_INVALIDO) -> int:
    """`1234.5` → 123450. Mais precisão do que o cêntimo (ou zeros à esquerda, sinal) é erro."""
    m = RE_MONTANTE.fullmatch((texto or "").strip())
    if not m:
        raise FicheiroInvalido(codigo)
    inteiro, fracao = m.group(1), m.group(2) or ""
    if fracao[2:].strip("0"):
        raise FicheiroInvalido(codigo)
    return int(inteiro) * 100 + int((fracao + "00")[:2])


# --- construção ---------------------------------------------------------------------------------


class _Construtor:
    def __init__(self, mensagem: str) -> None:
        self.mensagem = mensagem
        self.ns = _ns(mensagem)

    def raiz(self) -> Element:
        # Etiquetas sem namespace e `xmlns` na raiz: o ficheiro sai com o namespace por omissão.
        return Element("Document", {"xmlns": self.ns})

    def el(self, pai: Element, nome: str, texto: str | None = None, **atributos: str) -> Element:
        filho = SubElement(pai, nome, atributos)
        if texto is not None:
            filho.text = texto
        return filho

    def caminho(self, pai: Element, caminho: str, texto: str | None = None) -> Element:
        *meio, ultimo = caminho.split("/")
        for nome in meio:
            pai = self.el(pai, nome)
        return self.el(pai, ultimo, texto)

    def montante(self, pai: Element, nome: str, centimos: int) -> Element:
        return self.el(pai, nome, _montante(centimos), Ccy=MOEDA)

    def conta(self, pai: Element, nome: str, conta: str) -> None:
        ident = self.el(self.el(pai, nome), "Id")
        if RE_IBAN.fullmatch(conta):
            self.el(ident, "IBAN", conta)
        else:
            self.caminho(ident, "Othr/Id", conta)

    def agente(self, pai: Element, nome: str, banco: str, bic: str | None) -> None:
        fin = self.el(self.el(pai, nome), "FinInstnId")
        if bic:
            self.el(fin, "BICFI", bic)
        else:
            self.caminho(fin, "Othr/Id", banco)

    def parte(self, pai: Element, nome: str, nome_parte: str | None, ident: str) -> None:
        parte = self.el(pai, nome)
        if nome_parte:
            self.el(parte, "Nm", nome_parte)
        self.caminho(parte, "Id/OrgId/Othr/Id", ident)

    def serializar(self, raiz: Element) -> bytes:
        conteudo: bytes = tostring(raiz, encoding="utf-8", xml_declaration=True) + b"\n"
        # Valida-se o que sai, relido como o banco o lê: fora do XSD nunca segue para o banco.
        if not _cumpre_xsd(self.mensagem, _analisar(conteudo)):
            raise LoteInvalido(CodigoErro.ESQUEMA_INVALIDO)
        return conteudo


def _agora() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


# --- leitura ------------------------------------------------------------------------------------


class _Leitor:
    def __init__(self, mensagem: str) -> None:
        self.ns = _ns(mensagem)

    def _q(self, caminho: str) -> str:
        return "/".join(f"{{{self.ns}}}{p}" for p in caminho.split("/"))

    def um(self, el: Element, caminho: str) -> Element | None:
        return el.find(self._q(caminho))

    def todos(self, el: Element, caminho: str) -> list[Element]:
        return el.findall(self._q(caminho))

    def texto(self, el: Element, caminho: str) -> str | None:
        """O texto exato: identificadores e códigos com espaços falham a validação (B4)."""
        filho = el.find(self._q(caminho))
        if filho is None or filho.text is None:
            return None
        return filho.text

    def montante(self, el: Element, caminho: str, *, positivo: bool = True) -> int:
        filho = self.um(el, caminho)
        if filho is None:
            raise FicheiroInvalido(CodigoErro.VALOR_INVALIDO)
        if filho.get("Ccy") != MOEDA:
            raise FicheiroInvalido(CodigoErro.MOEDA_INVALIDA)
        valor = _centimos(filho.text)
        if positivo and valor <= 0:
            raise FicheiroInvalido(CodigoErro.VALOR_INVALIDO)
        return valor

    def data(self, el: Element, caminho: str) -> date:
        texto = (self.texto(el, caminho) or "").strip()
        try:
            return date.fromisoformat(texto[:10])
        except ValueError as exc:
            raise FicheiroInvalido(CodigoErro.DATA_INVALIDA) from exc


def _analisar(conteudo: bytes) -> Element:
    """XML sem DTD, entidades nem referências externas (XXE, "billion laughs"), com limites de
    tamanho e de profundidade e sem dados suplementares, antes de qualquer validação."""
    if len(conteudo) > TAMANHO_MAX_XML:
        raise FicheiroInvalido(CodigoErro.FICHEIRO_GRANDE)
    try:
        raiz: Element = XmlSeguro.fromstring(
            conteudo, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (
        XmlSeguro.ParseError,
        DefusedXmlException,
        ValueError,
        LookupError,  # encoding desconhecido na declaração XML
        RecursionError,
        MemoryError,
    ) as exc:
        raise FicheiroInvalido(CodigoErro.XML_MAL_FORMADO) from exc
    # Percurso iterativo (sem recursão): profundidade e elementos recusados.
    pilha = [(raiz, 1)]
    while pilha:
        elemento, nivel = pilha.pop()
        if nivel > PROFUNDIDADE_MAX:
            raise FicheiroInvalido(CodigoErro.ESQUEMA_INVALIDO)
        if elemento.tag.rpartition("}")[2] in ELEMENTOS_RECUSADOS:
            raise FicheiroInvalido(CodigoErro.ESQUEMA_INVALIDO)
        pilha.extend((filho, nivel + 1) for filho in elemento)
    return raiz


def _ler(conteudo: bytes, mensagens: Iterable[str]) -> tuple[str, Element]:
    raiz = _analisar(conteudo)
    for mensagem in mensagens:
        if raiz.tag == f"{{{_ns(mensagem)}}}Document":
            if not _cumpre_xsd(mensagem, raiz):
                raise FicheiroInvalido(CodigoErro.ESQUEMA_INVALIDO)
            return mensagem, raiz
    raise FicheiroInvalido(CodigoErro.MENSAGEM_DESCONHECIDA)


def _lote_de_msg_id(texto: str | None) -> str:
    if texto is None or not RE_MSG_ID.fullmatch(texto):
        raise FicheiroInvalido(CodigoErro.LOTE_INVALIDO)
    return str(uuid.UUID(hex=texto))


def _referencias_unicas(referencia: str | None, vistas: set[str]) -> str:
    if referencia is None or not RE_REFERENCIA.fullmatch(referencia):
        raise FicheiroInvalido(CodigoErro.REFERENCIA_INVALIDA)
    if referencia in vistas:
        raise FicheiroInvalido(CodigoErro.REFERENCIA_DUPLICADA)
    vistas.add(referencia)
    return referencia


def _confere_banco(leitor: _Leitor, el: Element, caminho: str, banco: str) -> None:
    """Se o ficheiro identifica o banco por Othr/Id, tem de ser o banco da ligação.

    Sem identificação também se aceita: o ficheiro já veio assinado com a chave PGP do banco.
    """
    declarado = leitor.texto(el, caminho)
    if declarado is not None and declarado != banco:
        raise FicheiroInvalido(CodigoErro.BANCO_DIVERGENTE)


def _confere_estados(
    leitor: _Leitor, el: Element, campo: str, registos: list[RegistoRetorno]
) -> None:
    """O estado do grupo (ou do PmtInf) e o NbOfTxsPerSts têm de bater com as instruções (B1).

    ACSC: todas executadas; RJCT: todas recusadas; PART: mistura; sem estado: aceite. Outro estado
    (PDNG, ACTC, RCVD…) não é um retorno final.
    """
    estados = {r.estado for r in registos}
    declarado = leitor.texto(el, campo)
    if declarado is not None:
        if declarado not in (*ESTADOS, "PART"):
            raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
        if declarado in ESTADOS and estados != {ESTADOS[declarado]}:
            raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
    for detalhe in leitor.todos(el, "NbOfTxsPerSts"):
        estado = ESTADOS.get(leitor.texto(detalhe, "DtldSts") or "")
        if estado is None:
            raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
        if leitor.texto(detalhe, "DtldNbOfTxs") != str(
            sum(1 for r in registos if r.estado == estado)
        ):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)


class FormatoIso20022:
    identificador = "iso20022-v1"
    extensao = ".xml"

    def __init__(self, *, conta_flg: str, bic: str | None = None) -> None:
        if not RE_CONTA.fullmatch(conta_flg):
            raise ValueError("conta FLG inválida")
        if bic is not None and not RE_BIC.fullmatch(bic):
            raise ValueError("BIC inválido")
        self.conta_flg = conta_flg
        self.bic = bic
        for mensagem in MENSAGENS:  # falha no arranque, não no primeiro lote (B3)
            esquema(mensagem)

    def __repr__(self) -> str:
        return f"FormatoIso20022(conta_flg=***, bic={self.bic!r})"

    # --- Kixi → banco -------------------------------------------------------------------------

    def gerar_lote(self, lote: Lote) -> bytes:
        validar_lote(lote)
        try:
            msg_id = uuid.UUID(lote.lote_id)
        except ValueError:
            raise LoteInvalido(CodigoErro.LOTE_INVALIDO) from None
        if str(msg_id) != lote.lote_id:  # forma canónica: o id volta igual no retorno
            raise LoteInvalido(CodigoErro.LOTE_INVALIDO)
        mensagem, tipo_registo = MENSAGEM_DO_LOTE[lote.tipo]
        if any(r.tipo != tipo_registo for r in lote.registos):
            raise LoteInvalido(CodigoErro.TIPO_INVALIDO)
        if mensagem == PAIN_008:
            return self._pain_008(lote, msg_id.hex)
        return self._pain_001(lote, msg_id.hex)

    def _cabecalho(self, x: _Construtor, pai: Element, msg_id: str, lote: Lote) -> None:
        grupo = x.el(pai, "GrpHdr")
        x.el(grupo, "MsgId", msg_id)
        x.el(grupo, "CreDtTm", _agora())
        x.el(grupo, "NbOfTxs", str(len(lote.registos)))
        x.el(grupo, "CtrlSum", _montante(lote.total))
        x.parte(grupo, "InitgPty", NOME_KIXI, ID_KIXI)

    def _pain_008(self, lote: Lote, msg_id: str) -> bytes:
        x = _Construtor(PAIN_008)
        raiz = x.raiz()
        corpo = x.el(raiz, "CstmrDrctDbtInitn")
        self._cabecalho(x, corpo, msg_id, lote)
        pmt = x.el(corpo, "PmtInf")
        x.el(pmt, "PmtInfId", lote.tipo)
        x.el(pmt, "PmtMtd", "DD")
        x.el(pmt, "NbOfTxs", str(len(lote.registos)))
        x.el(pmt, "CtrlSum", _montante(lote.total))
        x.el(pmt, "ReqdColltnDt", lote.data.isoformat())
        x.parte(pmt, "Cdtr", NOME_KIXI, ID_KIXI)
        x.conta(pmt, "CdtrAcct", self.conta_flg)
        x.agente(pmt, "CdtrAgt", lote.banco, self.bic)
        for r in lote.registos:
            tx = x.el(pmt, "DrctDbtTxInf")
            x.caminho(tx, "PmtId/EndToEndId", r.referencia)
            x.montante(tx, "InstdAmt", r.valor)
            x.agente(tx, "DbtrAgt", lote.banco, self.bic)
            x.el(tx, "Dbtr")
            x.conta(tx, "DbtrAcct", r.conta)
        return x.serializar(raiz)

    def _pain_001(self, lote: Lote, msg_id: str) -> bytes:
        x = _Construtor(PAIN_001)
        raiz = x.raiz()
        corpo = x.el(raiz, "CstmrCdtTrfInitn")
        self._cabecalho(x, corpo, msg_id, lote)
        pmt = x.el(corpo, "PmtInf")
        x.el(pmt, "PmtInfId", lote.tipo)
        x.el(pmt, "PmtMtd", "TRF")
        x.el(pmt, "NbOfTxs", str(len(lote.registos)))
        x.el(pmt, "CtrlSum", _montante(lote.total))
        x.caminho(pmt, "ReqdExctnDt/Dt", lote.data.isoformat())
        x.parte(pmt, "Dbtr", NOME_KIXI, ID_KIXI)
        x.conta(pmt, "DbtrAcct", self.conta_flg)
        x.agente(pmt, "DbtrAgt", lote.banco, self.bic)
        for r in lote.registos:
            tx = x.el(pmt, "CdtTrfTxInf")
            x.caminho(tx, "PmtId/EndToEndId", r.referencia)
            x.montante(x.el(tx, "Amt"), "InstdAmt", r.valor)
            x.agente(tx, "CdtrAgt", lote.banco, self.bic)
            x.conta(tx, "CdtrAcct", r.conta)
        return x.serializar(raiz)

    def ler_lote(self, conteudo: bytes, banco_esperado: str) -> Lote:
        """Lado do banco (simulador e testes): valida o lote como o banco o faria."""
        mensagem, raiz = _ler(conteudo, (PAIN_008, PAIN_001))
        x = _Leitor(mensagem)
        debito = mensagem == PAIN_008
        corpo = raiz[0]
        grupo = x.um(corpo, "GrpHdr")
        pmts = x.todos(corpo, "PmtInf")
        if grupo is None or len(pmts) != 1:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO)
        pmt = pmts[0]
        lote_id = _lote_de_msg_id(x.texto(grupo, "MsgId"))
        tipo = x.texto(pmt, "PmtInfId")
        if tipo not in TIPOS_LOTE or MENSAGEM_DO_LOTE[tipo][0] != mensagem:
            raise FicheiroInvalido(CodigoErro.TIPO_LOTE_INVALIDO)
        agente = "CdtrAgt" if debito else "DbtrAgt"
        _confere_banco(x, pmt, f"{agente}/FinInstnId/Othr/Id", banco_esperado)
        data = x.data(pmt, "ReqdColltnDt" if debito else "ReqdExctnDt/Dt")
        registos: list[RegistoInstrucao] = []
        vistas: set[str] = set()
        for tx in x.todos(pmt, "DrctDbtTxInf" if debito else "CdtTrfTxInf"):
            referencia = _referencias_unicas(x.texto(tx, "PmtId/EndToEndId"), vistas)
            valor = x.montante(tx, "InstdAmt" if debito else "Amt/InstdAmt")
            conta_el = "DbtrAcct" if debito else "CdtrAcct"
            conta = x.texto(tx, f"{conta_el}/Id/IBAN") or x.texto(tx, f"{conta_el}/Id/Othr/Id")
            if conta is None or not RE_CONTA.fullmatch(conta):
                raise FicheiroInvalido(CodigoErro.CONTA_INVALIDA)
            registos.append(
                RegistoInstrucao(referencia, "debito" if debito else "credito", conta, valor)
            )
        total = sum(r.valor for r in registos)
        if x.texto(grupo, "NbOfTxs") != str(len(registos)):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if _centimos(x.texto(grupo, "CtrlSum"), CodigoErro.CONTROLO_MAL_FORMADO) != total:
            raise FicheiroInvalido(CodigoErro.TOTAL_DIVERGENTE)
        return Lote(lote_id, banco_esperado, tipo, data, tuple(registos))

    # --- banco → Kixi: retorno (pain.002) -----------------------------------------------------

    def gerar_retorno(self, retorno: Retorno) -> bytes:
        """Lado do banco (simulador e testes)."""
        x = _Construtor(PAIN_002)
        raiz = x.raiz()
        corpo = x.el(raiz, "CstmrPmtStsRpt")
        grupo = x.el(corpo, "GrpHdr")
        x.el(grupo, "MsgId", f"RET{uuid.uuid4().hex[:29].upper()}")
        x.el(grupo, "CreDtTm", f"{retorno.data.isoformat()}T18:00:00+01:00")
        x.parte(grupo, "InitgPty", None, retorno.banco)
        original = x.el(corpo, "OrgnlGrpInfAndSts")
        x.el(original, "OrgnlMsgId", uuid.UUID(retorno.lote_id).hex)
        x.el(original, "OrgnlMsgNmId", MENSAGEM_DO_LOTE[retorno.tipo][0])
        x.el(original, "OrgnlNbOfTxs", str(len(retorno.registos)))
        x.el(original, "OrgnlCtrlSum", _montante(retorno.total))
        pmt = x.el(corpo, "OrgnlPmtInfAndSts")
        x.el(pmt, "OrgnlPmtInfId", retorno.tipo)
        x.el(pmt, "OrgnlNbOfTxs", str(len(retorno.registos)))
        x.el(pmt, "OrgnlCtrlSum", _montante(retorno.total))
        codigo_estado = {v: k for k, v in ESTADOS.items()}
        for r in retorno.registos:
            tx = x.el(pmt, "TxInfAndSts")
            x.el(tx, "OrgnlEndToEndId", r.referencia)
            x.el(tx, "TxSts", codigo_estado[r.estado])
            if r.motivo:
                x.caminho(tx, "StsRsnInf/Rsn/Cd", r.motivo)
            x.montante(x.caminho(tx, "OrgnlTxRef/Amt"), "InstdAmt", r.valor)
        return x.serializar(raiz)

    def ler_retorno(self, conteudo: bytes, banco_esperado: str) -> Retorno:
        _, raiz = _ler(conteudo, (PAIN_002,))
        x = _Leitor(PAIN_002)
        corpo = raiz[0]
        _confere_banco(x, corpo, "GrpHdr/InitgPty/Id/OrgId/Othr/Id", banco_esperado)
        data = x.data(corpo, "GrpHdr/CreDtTm")
        original = x.um(corpo, "OrgnlGrpInfAndSts")
        if original is None:  # o XSD já o exige; isto é para o verificador de tipos
            raise FicheiroInvalido(CodigoErro.CONTROLO_EM_FALTA)
        lote_id = _lote_de_msg_id(x.texto(original, "OrgnlMsgId"))
        if x.texto(original, "OrgnlMsgNmId") not in (PAIN_008, PAIN_001):
            raise FicheiroInvalido(CodigoErro.MENSAGEM_DESCONHECIDA)
        # Os totais de controlo são obrigatórios, como no cabeçalho do csv-v1.  # a confirmar
        n_texto = x.texto(original, "OrgnlNbOfTxs")
        soma_texto = x.texto(original, "OrgnlCtrlSum")
        if n_texto is None or soma_texto is None:
            raise FicheiroInvalido(CodigoErro.CONTROLO_EM_FALTA)

        pmts = x.todos(corpo, "OrgnlPmtInfAndSts")
        if not pmts:
            raise FicheiroInvalido(CodigoErro.SEM_REGISTOS)
        if len(pmts) > 1:
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO)
        pmt = pmts[0]
        tipo = x.texto(pmt, "OrgnlPmtInfId")
        if tipo not in TIPOS_LOTE:
            raise FicheiroInvalido(CodigoErro.TIPO_LOTE_INVALIDO)
        if MENSAGEM_DO_LOTE[tipo][0] != x.texto(original, "OrgnlMsgNmId"):
            raise FicheiroInvalido(CodigoErro.TIPO_LOTE_INVALIDO)

        registos: list[RegistoRetorno] = []
        vistas: set[str] = set()
        for tx in x.todos(pmt, "TxInfAndSts"):
            referencia = _referencias_unicas(x.texto(tx, "OrgnlEndToEndId"), vistas)
            estado = ESTADOS.get(x.texto(tx, "TxSts") or "")
            if estado is None:  # pendente (PDNG, ACTC, ACCP…) não é um retorno final
                raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
            motivos = [
                m
                for r in x.todos(tx, "StsRsnInf")
                if (m := x.texto(r, "Rsn/Cd") or x.texto(r, "Rsn/Prtry"))
            ]
            # Recusado exige motivo; executado não leva motivo.  # a confirmar com o banco
            if (estado == "recusado") != bool(motivos) or len(motivos) > 1:
                raise FicheiroInvalido(CodigoErro.MOTIVO_INVALIDO)
            motivo = motivos[0] if motivos else ""
            if motivo and not RE_MOTIVO.fullmatch(motivo):
                raise FicheiroInvalido(CodigoErro.MOTIVO_INVALIDO)
            valor = x.montante(tx, "OrgnlTxRef/Amt/InstdAmt")
            registos.append(RegistoRetorno(referencia, estado, valor, motivo))
        if not registos:
            raise FicheiroInvalido(CodigoErro.SEM_REGISTOS)
        _confere_estados(x, original, "GrpSts", registos)
        _confere_estados(x, pmt, "PmtInfSts", registos)

        total = sum(r.valor for r in registos)
        if n_texto != str(len(registos)):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if _centimos(soma_texto, CodigoErro.CONTROLO_MAL_FORMADO) != total:
            raise FicheiroInvalido(CodigoErro.TOTAL_DIVERGENTE)
        pmt_n, pmt_soma = x.texto(pmt, "OrgnlNbOfTxs"), x.texto(pmt, "OrgnlCtrlSum")
        if pmt_n is not None and pmt_n != str(len(registos)):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if pmt_soma is not None and _centimos(pmt_soma, CodigoErro.CONTROLO_MAL_FORMADO) != total:
            raise FicheiroInvalido(CodigoErro.TOTAL_DIVERGENTE)
        return Retorno(lote_id, banco_esperado, tipo, data, tuple(registos))

    def lote_do_retorno(self, conteudo: bytes) -> str | None:
        """Melhor esforço, mesmo com o ficheiro inválido (sem validar o XSD)."""
        try:
            raiz = _analisar(conteudo)
        except FicheiroInvalido:
            return None
        if raiz.tag != f"{{{_ns(PAIN_002)}}}Document":
            return None
        texto = _Leitor(PAIN_002).texto(raiz, "CstmrPmtStsRpt/OrgnlGrpInfAndSts/OrgnlMsgId")
        try:
            return _lote_de_msg_id(texto)
        except FicheiroInvalido:
            return None

    # --- banco de custódia → Kixi: extrato da conta FLG (camt.053) ----------------------------

    def e_extrato(self, conteudo: bytes) -> bool:
        try:
            raiz = _analisar(conteudo)
        except FicheiroInvalido:
            return False  # o ler_retorno rejeita-o depois com `xml_mal_formado`
        return raiz.tag == f"{{{_ns(CAMT_053)}}}Document"

    def gerar_extrato(self, extrato: Extrato) -> bytes:
        """Lado do banco (simulador e testes)."""
        x = _Construtor(CAMT_053)
        raiz = x.raiz()
        corpo = x.el(raiz, "BkToCstmrStmt")
        grupo = x.el(corpo, "GrpHdr")
        x.el(grupo, "MsgId", f"EXT{uuid.uuid4().hex[:29].upper()}")
        x.el(grupo, "CreDtTm", f"{extrato.data.isoformat()}T23:59:00+01:00")
        stmt = x.el(corpo, "Stmt")
        x.el(stmt, "Id", f"{extrato.banco}{extrato.data:%Y%m%d}")
        conta = x.el(stmt, "Acct")
        ident = x.el(conta, "Id")
        if RE_IBAN.fullmatch(self.conta_flg):
            x.el(ident, "IBAN", self.conta_flg)
        else:
            x.caminho(ident, "Othr/Id", self.conta_flg)
        x.el(conta, "Ccy", MOEDA)
        x.caminho(conta, "Svcr/FinInstnId/Othr/Id", extrato.banco)
        for codigo, saldo in (("OPBD", extrato.saldo_inicial), ("CLBD", extrato.saldo_final)):
            bal = x.el(stmt, "Bal")
            x.caminho(bal, "Tp/CdOrPrtry/Cd", codigo)
            x.montante(bal, "Amt", abs(saldo))
            x.el(bal, "CdtDbtInd", "DBIT" if saldo < 0 else "CRDT")
            x.caminho(bal, "Dt/Dt", extrato.data.isoformat())
        x.caminho(stmt, "TxsSummry/TtlNtries/NbOfNtries", str(len(extrato.movimentos)))
        for m in extrato.movimentos:
            ntry = x.el(stmt, "Ntry")
            x.montante(ntry, "Amt", abs(m.valor))
            x.el(ntry, "CdtDbtInd", "DBIT" if m.valor < 0 else "CRDT")
            x.caminho(ntry, "Sts/Cd", "BOOK")
            x.caminho(ntry, "BookgDt/Dt", extrato.data.isoformat())
            x.el(ntry, "BkTxCd")
            x.caminho(ntry, "NtryDtls/TxDtls/Refs/EndToEndId", m.referencia)
        return x.serializar(raiz)

    def ler_extrato(self, conteudo: bytes, banco_esperado: str) -> Extrato:
        _, raiz = _ler(conteudo, (CAMT_053,))
        x = _Leitor(CAMT_053)
        stmts = x.todos(raiz, "BkToCstmrStmt/Stmt")
        if len(stmts) != 1:  # a confirmar: um extrato por ficheiro
            raise FicheiroInvalido(CodigoErro.CONTROLO_MAL_FORMADO)
        stmt = stmts[0]
        conta = x.texto(stmt, "Acct/Id/IBAN") or x.texto(stmt, "Acct/Id/Othr/Id")
        if conta != self.conta_flg:
            raise FicheiroInvalido(CodigoErro.CONTA_DIVERGENTE)
        moeda = x.texto(stmt, "Acct/Ccy")
        if moeda is not None and moeda != MOEDA:
            raise FicheiroInvalido(CodigoErro.MOEDA_INVALIDA)
        _confere_banco(x, stmt, "Acct/Svcr/FinInstnId/Othr/Id", banco_esperado)

        saldos: dict[str, list[tuple[int, date]]] = {"OPBD": [], "CLBD": []}
        for bal in x.todos(stmt, "Bal"):
            codigo = x.texto(bal, "Tp/CdOrPrtry/Cd")
            if codigo not in saldos:
                continue  # outros saldos (intradiário, disponível) não entram na conta
            valor = x.montante(bal, "Amt", positivo=False)
            sinal = -1 if x.texto(bal, "CdtDbtInd") == "DBIT" else 1
            quando = (
                x.data(bal, "Dt/Dt") if x.um(bal, "Dt/Dt") is not None else x.data(bal, "Dt/DtTm")
            )
            saldos[codigo].append((sinal * valor, quando))
        if any(len(v) != 1 for v in saldos.values()):
            raise FicheiroInvalido(CodigoErro.CONTROLO_EM_FALTA)
        (saldo_inicial, _), (saldo_final, data) = saldos["OPBD"][0], saldos["CLBD"][0]

        movimentos: list[Movimento] = []
        vistas: set[str] = set()
        for ntry in x.todos(stmt, "Ntry"):
            if x.texto(ntry, "Sts/Cd") != "BOOK":  # a confirmar: movimentos pendentes
                raise FicheiroInvalido(CodigoErro.ESTADO_INVALIDO)
            valor = x.montante(ntry, "Amt")
            detalhes = x.todos(ntry, "NtryDtls/TxDtls")
            if len(detalhes) != 1:  # a confirmar: lançamentos agrupados (batch booking)
                raise FicheiroInvalido(CodigoErro.LINHA_MAL_FORMADA)
            referencia = _referencias_unicas(x.texto(detalhes[0], "Refs/EndToEndId"), vistas)
            sinal = -1 if x.texto(ntry, "CdtDbtInd") == "DBIT" else 1
            movimentos.append(Movimento(referencia, sinal * valor))

        n_texto = x.texto(stmt, "TxsSummry/TtlNtries/NbOfNtries")
        if n_texto is not None and n_texto != str(len(movimentos)):
            raise FicheiroInvalido(CodigoErro.REGISTOS_DIVERGENTE)
        if saldo_inicial + sum(m.valor for m in movimentos) != saldo_final:
            raise FicheiroInvalido(CodigoErro.SALDO_DIVERGENTE)
        return Extrato(banco_esperado, data, saldo_inicial, saldo_final, tuple(movimentos))
