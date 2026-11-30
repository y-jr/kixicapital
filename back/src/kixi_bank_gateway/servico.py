"""Lógica do gateway, sem Celery (o `worker.py` é só uma casca fina).

- `tratar_enviar_lote`: decifra o pedido, gera o ficheiro, assina e cifra, arquiva, envia e
  responde com `kixi.liquidacao.registar_envio`. Idempotente por `lote_id` (contrato da fila).
- `recolher_retornos`: por cada ficheiro novo do banco, arquiva-o tal como chegou, valida-o
  (PGP + esquema) e publica `kixi.liquidacao.importar_retorno` com `valido` verdadeiro ou falso.

Os logs levam só códigos, o banco, o lote e o sha256 — nunca n.º de conta nem o conteúdo.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .adaptadores import AdaptadorBanco, ErroTransporte, nome_valido
from .arquivo import Arquivo, ErroArquivo, ObjetoJaExiste, chave_objeto
from .envelope import EnvelopeInvalido, abrir, id_do_envelope, selar
from .formato import (
    RE_DATA,
    RE_LOTE_ID,
    CodigoErro,
    FicheiroInvalido,
    Formato,
    Lote,
    LoteInvalido,
    RegistoInstrucao,
    nome_ficheiro_lote,
    sha256,
)
from .pgp import ErroPgp, Pgp

log = logging.getLogger("kixi_bank_gateway")

FILA_KIXI = "kixi"
TAREFA_REGISTAR_ENVIO = "kixi.liquidacao.registar_envio"
TAREFA_IMPORTAR_RETORNO = "kixi.liquidacao.importar_retorno"
AAD_ENVIAR_LOTE = "enviar_lote"
AAD_REGISTAR_ENVIO = "registar_envio"
AAD_IMPORTAR_RETORNO = "importar_retorno"

EnviarTarefa = Callable[[str, list[Any], str], None]  # (nome, args, fila)
Trinco = Callable[[str], AbstractContextManager[bool]]


class Ocupado(RuntimeError):
    """Outro processo está a tratar o mesmo lote; tentar mais tarde."""


@contextlib.contextmanager
def sem_trinco(_nome: str) -> Iterator[bool]:
    yield True


@dataclass(frozen=True)
class LigacaoBanco:
    codigo: str
    formato: Formato
    fingerprint_pgp: str
    abrir_adaptador: Callable[[], AdaptadorBanco]


@dataclass
class Contexto:
    chave_fila: bytes = field(repr=False)
    arquivo: Arquivo
    pgp: Pgp
    bancos: Mapping[str, LigacaoBanco]
    enviar_tarefa: EnviarTarefa
    relogio: Callable[[], datetime]
    trinco: Trinco = sem_trinco
    tamanho_max_retorno: int = 64 * 1024 * 1024


# --- envio --------------------------------------------------------------------------------------


def chave_recibo(lote_id: str) -> str:
    return f"recibos/envio/{lote_id}.json"


def _impressao_lote(dados: Mapping[str, Any]) -> str:
    """Resumo do pedido, para detetar um reenvio com conteúdo diferente (sem o guardar)."""
    return sha256(json.dumps(dados, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def lote_da_mensagem(dados: Mapping[str, Any]) -> Lote:
    """Converte o JSON do contrato num `Lote`, recusando tipos errados (bool não é inteiro)."""
    try:
        texto_data = dados["data"]
        if not isinstance(texto_data, str) or not RE_DATA.fullmatch(texto_data):
            raise LoteInvalido(CodigoErro.DATA_INVALIDA)
        registos = dados["registos"]
        if not isinstance(registos, list):
            raise LoteInvalido("mensagem_invalida")
        instrucoes = []
        for r in registos:
            if not isinstance(r, dict):
                raise LoteInvalido("mensagem_invalida")
            campos = (r["referencia"], r["tipo"], r["conta"])
            if not all(isinstance(c, str) for c in campos):
                raise LoteInvalido("mensagem_invalida")
            if type(r["valor"]) is not int:
                raise LoteInvalido(CodigoErro.VALOR_INVALIDO)
            instrucoes.append(RegistoInstrucao(*campos, r["valor"]))
        lote = Lote(
            dados["lote_id"],
            dados["banco"],
            dados["tipo"],
            date.fromisoformat(texto_data),
            tuple(instrucoes),
        )
    except (KeyError, TypeError) as exc:
        raise LoteInvalido("mensagem_invalida") from exc
    except ValueError as exc:
        if isinstance(exc, LoteInvalido):
            raise
        raise LoteInvalido(CodigoErro.DATA_INVALIDA) from exc
    if not all(isinstance(v, str) for v in (lote.lote_id, lote.banco, lote.tipo)):
        raise LoteInvalido("mensagem_invalida")
    return lote


def _responder_envio(ctx: Contexto, resultado: Mapping[str, Any]) -> None:
    envelope = selar(ctx.chave_fila, AAD_REGISTAR_ENVIO, str(resultado["lote_id"]), resultado)
    ctx.enviar_tarefa(TAREFA_REGISTAR_ENVIO, [envelope], FILA_KIXI)


def _falha(lote_id: str, banco: str | None, erro: str, **extra: Any) -> dict[str, Any]:
    return {
        "lote_id": lote_id,
        "banco": banco,
        "ok": False,
        "erro": erro,
        "nome": extra.get("nome"),
        "sha256": extra.get("sha256"),
        "caminho_objeto": extra.get("caminho_objeto"),
        "enviado_em": None,
    }


def tratar_enviar_lote(
    ctx: Contexto, envelope: object, id_: str | None = None, *, ultima_tentativa: bool = True
) -> dict[str, Any] | None:
    """Trata `gateway.enviar_lote`. Devolve o resultado publicado (ou None se recusado).

    Com `ultima_tentativa=False`, uma falha transitória (SFTP, arquivo) propaga a exceção
    para a tarefa repetir; na última tentativa responde `ok: false`.
    """
    try:
        dados = abrir(ctx.chave_fila, AAD_ENVIAR_LOTE, envelope, id_)
    except EnvelopeInvalido as exc:
        log.warning(
            "envelope_recusado",
            extra={
                "tarefa": AAD_ENVIAR_LOTE,
                "codigo": str(exc),
                "id": id_ or id_do_envelope(envelope),
            },
        )
        return None
    lote_id = id_ or str(envelope["id"])  # type: ignore[index]  # abrir() já o validou
    if dados.get("lote_id") != lote_id or not RE_LOTE_ID.fullmatch(lote_id):
        log.warning(
            "envelope_recusado", extra={"tarefa": AAD_ENVIAR_LOTE, "codigo": "id_divergente"}
        )
        return None
    banco = dados.get("banco") if isinstance(dados.get("banco"), str) else None

    try:
        lote = lote_da_mensagem(dados)
    except LoteInvalido as exc:
        log.error("lote_invalido", extra={"lote_id": lote_id, "codigo": exc.codigo})
        resultado = _falha(lote_id, banco, exc.codigo)
        _responder_envio(ctx, resultado)
        return resultado
    ligacao = ctx.bancos.get(lote.banco)
    if ligacao is None:
        resultado = _falha(lote_id, lote.banco, "banco_desconhecido")
        log.error("lote_invalido", extra={"lote_id": lote_id, "codigo": "banco_desconhecido"})
        _responder_envio(ctx, resultado)
        return resultado

    with ctx.trinco(f"envio:{lote_id}") as obtido:
        if not obtido:
            raise Ocupado(lote_id)
        resultado = _enviar(
            ctx, ligacao, lote, _impressao_lote(dados), ultima_tentativa=ultima_tentativa
        )
    _responder_envio(ctx, resultado)
    return resultado


def _enviar(
    ctx: Contexto, ligacao: LigacaoBanco, lote: Lote, impressao: str, *, ultima_tentativa: bool
) -> dict[str, Any]:
    recibo_bruto = ctx.arquivo.ler(chave_recibo(lote.lote_id))
    if recibo_bruto is not None:
        recibo = json.loads(recibo_bruto)
        if recibo.get("impressao") != impressao:
            log.warning("reenvio_com_conteudo_diferente", extra={"lote_id": lote.lote_id})
        log.info("reenvio_idempotente", extra={"lote_id": lote.lote_id})
        return dict(recibo["resultado"])

    nome = nome_ficheiro_lote(lote, ligacao.formato)
    caminho = chave_objeto("envio", lote.banco, lote.data, nome)
    try:
        # Se uma tentativa anterior já arquivou o ficheiro, reenvia-se esse (mesmo sha256).
        conteudo = ctx.arquivo.ler(caminho)
        if conteudo is None:
            claro = ligacao.formato.gerar_lote(lote)
            conteudo = ctx.pgp.assinar_e_cifrar(claro, ligacao.fingerprint_pgp)
            ctx.arquivo.guardar(caminho, conteudo)
    except LoteInvalido as exc:
        log.error("lote_invalido", extra={"lote_id": lote.lote_id, "codigo": exc.codigo})
        return _falha(lote.lote_id, lote.banco, exc.codigo)
    except ErroPgp:
        log.error("pgp_falhou", extra={"lote_id": lote.lote_id})
        return _falha(lote.lote_id, lote.banco, "pgp_falhou")
    except ErroArquivo as exc:
        if not ultima_tentativa:
            raise
        log.error("arquivo_falhou", extra={"lote_id": lote.lote_id, "codigo": str(exc)})
        return _falha(lote.lote_id, lote.banco, str(exc))
    resumo = sha256(conteudo)
    conhecido = {"nome": nome, "sha256": resumo, "caminho_objeto": caminho}

    adaptador = ligacao.abrir_adaptador()
    try:
        adaptador.enviar(nome, conteudo)
    except ErroTransporte as exc:
        if not ultima_tentativa:
            raise
        log.error("envio_falhou", extra={"lote_id": lote.lote_id, "codigo": str(exc)})
        return _falha(lote.lote_id, lote.banco, str(exc), **conhecido)
    finally:
        adaptador.fechar()

    resultado = {
        "lote_id": lote.lote_id,
        "banco": lote.banco,
        "ok": True,
        "erro": None,
        **conhecido,
        "enviado_em": ctx.relogio().isoformat(timespec="seconds"),
    }
    recibo_json = json.dumps(
        {"resultado": resultado, "impressao": impressao}, separators=(",", ":")
    ).encode("utf-8")
    # Numa corrida com outra tentativa, o recibo que ficou vale (o ficheiro é o mesmo).
    with contextlib.suppress(ObjetoJaExiste):
        ctx.arquivo.guardar(chave_recibo(lote.lote_id), recibo_json, "application/json")
    log.info("lote_enviado", extra={"lote_id": lote.lote_id, "banco": lote.banco, "sha256": resumo})
    return resultado


# --- retornos -----------------------------------------------------------------------------------


def _arquivar_retorno(ctx: Contexto, banco: str, quando: date, nome: str, conteudo: bytes) -> str:
    caminho = chave_objeto("retorno", banco, quando, nome)
    try:
        ctx.arquivo.guardar(caminho, conteudo)
    except ObjetoJaExiste:
        # O banco repetiu o nome com outro conteúdo: guarda-se ao lado, nunca por cima.
        caminho = chave_objeto("retorno", banco, quando, f"{sha256(conteudo)[:16]}_{nome}")
        ctx.arquivo.guardar(caminho, conteudo)
    return caminho


def processar_retorno(
    ctx: Contexto, ligacao: LigacaoBanco, nome: str, conteudo: bytes
) -> dict[str, Any]:
    """Arquiva, valida e devolve o conteúdo de `importar_retorno` (ainda por selar)."""
    resumo = sha256(conteudo)
    recebido = ctx.relogio()
    caminho = _arquivar_retorno(ctx, ligacao.codigo, recebido.date(), nome, conteudo)
    mensagem: dict[str, Any] = {
        "banco": ligacao.codigo,
        "nome": nome,
        "sha256": resumo,
        "caminho_objeto": caminho,
        "recebido_em": recebido.isoformat(timespec="seconds"),
        "valido": True,
        "erro": None,
        "lote_id": None,
        "registos": [],
    }
    claro: bytes | None = None
    try:
        if len(conteudo) > ctx.tamanho_max_retorno:
            raise FicheiroInvalido(CodigoErro.FICHEIRO_GRANDE)
        claro = ctx.pgp.decifrar_e_verificar(conteudo, ligacao.fingerprint_pgp)
        retorno = ligacao.formato.ler_retorno(claro, ligacao.codigo)
    except FicheiroInvalido as exc:
        # Só se confia no cabeçalho de um ficheiro com assinatura válida.
        lote_id = ligacao.formato.lote_do_retorno(claro) if claro is not None else None
        mensagem.update(valido=False, erro=exc.codigo.value, lote_id=lote_id)
        log.error(
            "retorno_rejeitado",
            extra={"banco": ligacao.codigo, "sha256": resumo, "codigo": exc.codigo.value},
        )
        return mensagem
    mensagem["lote_id"] = retorno.lote_id
    mensagem["registos"] = [
        {"referencia": r.referencia, "estado": r.estado, "valor": r.valor, "motivo": r.motivo}
        for r in retorno.registos
    ]
    log.info(
        "retorno_valido",
        extra={
            "banco": ligacao.codigo,
            "sha256": resumo,
            "lote_id": retorno.lote_id,
            "registos": len(retorno.registos),
        },
    )
    return mensagem


def publicar_retorno(ctx: Contexto, mensagem: Mapping[str, Any]) -> None:
    envelope = selar(ctx.chave_fila, AAD_IMPORTAR_RETORNO, str(mensagem["sha256"]), mensagem)
    ctx.enviar_tarefa(TAREFA_IMPORTAR_RETORNO, [envelope], FILA_KIXI)


def recolher_retornos(ctx: Contexto, banco: str) -> list[dict[str, Any]]:
    """Trata `gateway.recolher_retornos(banco)`. Devolve as mensagens publicadas."""
    ligacao = ctx.bancos.get(banco)
    if ligacao is None:
        raise ValueError("banco não configurado")
    publicadas: list[dict[str, Any]] = []
    with ctx.trinco(f"retornos:{banco}") as obtido:
        if not obtido:
            log.info("recolha_em_curso", extra={"banco": banco})
            return publicadas
        adaptador = ligacao.abrir_adaptador()
        try:
            for nome in adaptador.listar_retornos():
                if not nome_valido(nome):
                    continue
                try:
                    conteudo = adaptador.descarregar(nome)
                except ErroTransporte as exc:
                    if str(exc) != "ficheiro_grande":
                        raise
                    # Fica no servidor para tratamento manual; não se descarrega nem arquiva.
                    log.error("retorno_demasiado_grande", extra={"banco": banco})
                    continue
                mensagem = processar_retorno(ctx, ligacao, nome, conteudo)
                publicar_retorno(ctx, mensagem)
                # Só depois de arquivado e publicado: se cair antes, volta a ser trazido e o
                # backend ignora-o pelo sha256 (TC-09).
                adaptador.marcar_processado(nome)
                publicadas.append(mensagem)
        finally:
            adaptador.fechar()
    return publicadas
