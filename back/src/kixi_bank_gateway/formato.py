"""Formato dos ficheiros trocados com o banco (RF-BAN-01/03).

Formato provisório (CSV com cabeçalho de controlo) até ao acordo com o banco piloto.
O resto do sistema só conhece `Lote`/`RegistoRetorno`; trocar de formato = novo adaptador.

    #KIXI;versao=1;banco=BAI;lote=<uuid>;data=2026-11-05;registos=6;total=150000000
    referencia;tipo;conta;valor
    contrib:K-1029:3:<participacao>;debito;0040...;25000000
"""

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import date

VERSAO_FORMATO = 1


class FicheiroInvalido(ValueError):
    """O ficheiro é rejeitado inteiro (RF-BAN-03, TC-10)."""


@dataclass(frozen=True, slots=True)
class RegistoInstrucao:
    referencia: str  # chave de idempotência; o banco devolve-a no retorno
    tipo: str        # debito | credito
    conta: str
    valor: int       # cêntimos


@dataclass(frozen=True, slots=True)
class RegistoRetorno:
    referencia: str
    estado: str      # executado | recusado
    valor: int
    motivo: str = ""


def gerar_ficheiro(banco: str, lote_id: str, data: date,
                   registos: list[RegistoInstrucao]) -> bytes:
    total = sum(r.valor for r in registos)
    saida = io.StringIO()
    saida.write(f"#KIXI;versao={VERSAO_FORMATO};banco={banco};lote={lote_id};"
                f"data={data.isoformat()};registos={len(registos)};total={total}\n")
    escritor = csv.writer(saida, delimiter=";", lineterminator="\n")
    escritor.writerow(["referencia", "tipo", "conta", "valor"])
    for r in registos:
        escritor.writerow([r.referencia, r.tipo, r.conta, r.valor])
    return saida.getvalue().encode("utf-8")


def ler_retorno(
    conteudo: bytes, banco_esperado: str
) -> tuple[dict[str, str], list[RegistoRetorno]]:
    try:
        texto = conteudo.decode("utf-8")
        linha_controlo, corpo = texto.split("\n", 1)
    except (UnicodeDecodeError, ValueError) as exc:
        raise FicheiroInvalido("ficheiro ilegível") from exc
    if not linha_controlo.startswith("#KIXI;"):
        raise FicheiroInvalido("cabeçalho de controlo em falta")
    controlo = dict(parte.split("=", 1) for parte in linha_controlo[6:].split(";"))
    if controlo.get("versao") != str(VERSAO_FORMATO):
        raise FicheiroInvalido(f"versão de formato não suportada: {controlo.get('versao')}")
    if controlo.get("banco") != banco_esperado:
        raise FicheiroInvalido("banco do ficheiro não corresponde à ligação")

    leitor = csv.DictReader(io.StringIO(corpo), delimiter=";")
    try:
        registos = [RegistoRetorno(linha["referencia"], linha["estado"], int(linha["valor"]),
                                   linha.get("motivo") or "") for linha in leitor]
    except (KeyError, ValueError) as exc:
        raise FicheiroInvalido("linha mal formada") from exc

    if int(controlo.get("registos", -1)) != len(registos):
        raise FicheiroInvalido("número de registos não bate com o cabeçalho")
    if int(controlo.get("total", -1)) != sum(r.valor for r in registos):
        raise FicheiroInvalido("total não bate com o cabeçalho")
    return controlo, registos


def sha256(conteudo: bytes) -> str:
    """Identifica o ficheiro: reimportar o mesmo conteúdo não tem efeito (TC-09)."""
    return hashlib.sha256(conteudo).hexdigest()
