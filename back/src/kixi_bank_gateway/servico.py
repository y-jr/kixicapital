"""Lógica do gateway, sem Celery (o `worker.py` é só uma casca fina). Contrato da fila v1.1.

- `tratar_enviar_lote`: decifra o pedido, gera o ficheiro, assina e cifra, arquiva, envia e
  responde com `kixi.liquidacao.registar_envio` (`resultado`: enviado | falhado | incerto).
  - Idempotente por `lote_id`: o recibo terminal (também `falhado` e `incerto`) é gravado no
    arquivo ANTES de publicar; uma reentrega do mesmo lote não envia nada e republica o recibo.
- `recolher_retornos`: por cada ficheiro novo do banco, arquiva-o tal como chegou, valida-o
  (PGP + esquema) e publica `importar_retorno` ou, se for o extrato da conta FLG,
  `importar_extrato`, com `valido` verdadeiro ou falso.
- `reprocessar`: publica outra vez um ficheiro do arquivo (mensagem perdida na fila, M1).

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
from typing import Any, Literal

from .adaptadores import AdaptadorBanco, EnvioFalhado, ErroTransporte, nome_valido
from .arquivo import Arquivo, ErroArquivo, ObjetoJaExiste, chave_objeto
from .envelope import (
    VALIDADE_ENVIAR_LOTE,
    VALIDADE_PARA_O_BACKEND,
    AnelChaves,
    EnvelopeInvalido,
    abrir,
    id_do_envelope,
    kid_do_envelope,
    selar,
)
from .formato import (
    RE_BANCO,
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
TAREFA_IMPORTAR_EXTRATO = "kixi.liquidacao.importar_extrato"
AAD_ENVIAR_LOTE = "enviar_lote"
AAD_REGISTAR_ENVIO = "registar_envio"
AAD_IMPORTAR_RETORNO = "importar_retorno"
AAD_IMPORTAR_EXTRATO = "importar_extrato"

Resultado = Literal["enviado", "falhado", "incerto"]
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
    chave_fila: AnelChaves = field(repr=False)
    arquivo: Arquivo
    pgp: Pgp
    bancos: Mapping[str, LigacaoBanco]
    enviar_tarefa: EnviarTarefa
    relogio: Callable[[], datetime]
    trinco: Trinco = sem_trinco
    tamanho_max_retorno: int = 64 * 1024 * 1024


def _publicar(ctx: Contexto, tarefa: str, aad: str, id_: str, dados: Mapping[str, Any]) -> None:
    envelope = selar(
        ctx.chave_fila, aad, id_, dados, validade=VALIDADE_PARA_O_BACKEND, agora=ctx.relogio()
    )
    ctx.enviar_tarefa(tarefa, [envelope], FILA_KIXI)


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


def _mensagem_envio(
    lote_id: str, banco: str | None, resultado: Resultado, erro: str | None = None, **extra: Any
) -> dict[str, Any]:
    return {
        "lote_id": lote_id,
        "banco": banco,
        "resultado": resultado,
        "ok": resultado == "enviado",
        "erro": erro,
        "nome": extra.get("nome"),
        "sha256": extra.get("sha256"),
        "caminho_objeto": extra.get("caminho_objeto"),
        "enviado_em": extra.get("enviado_em"),
    }


def _gravar_recibo(ctx: Contexto, mensagem: Mapping[str, Any], impressao: str) -> dict[str, Any]:
    """Grava o recibo terminal ANTES de publicar (A1). Se já existir, vale o que lá está."""
    lote_id = str(mensagem["lote_id"])
    corpo = json.dumps({"resultado": mensagem, "impressao": impressao}, separators=(",", ":"))
    try:
        ctx.arquivo.guardar(chave_recibo(lote_id), corpo.encode("utf-8"), "application/json")
    except ObjetoJaExiste:
        existente = ctx.arquivo.ler(chave_recibo(lote_id))
        if existente is not None:
            return dict(json.loads(existente)["resultado"])
    except ErroArquivo:
        # Sem recibo gravado não se publica nada: um resultado não terminal deixaria o backend
        # gerar outro lote e uma reentrega deste enviar o ficheiro antigo.
        log.error("recibo_nao_gravado", extra={"lote_id": lote_id})
        raise
    return dict(mensagem)


def tratar_enviar_lote(
    ctx: Contexto, envelope: object, id_: str | None = None, *, ultima_tentativa: bool = True
) -> dict[str, Any] | None:
    """Trata `gateway.enviar_lote`. Devolve o resultado publicado (ou None se recusado).

    Com `ultima_tentativa=False`, uma falha CONFIRMADA (`EnvioFalhado`, arquivo indisponível)
    propaga a exceção para a tarefa repetir. Um envio `incerto` nunca se repete.
    """
    try:
        dados = abrir(
            ctx.chave_fila,
            AAD_ENVIAR_LOTE,
            envelope,
            id_,
            agora=ctx.relogio(),
            idade_maxima=VALIDADE_ENVIAR_LOTE,
        )
    except EnvelopeInvalido as exc:
        log.warning(
            "envelope_recusado",
            extra={
                "tarefa": AAD_ENVIAR_LOTE,
                "codigo": str(exc),
                "id": id_ or id_do_envelope(envelope),
                "kid": kid_do_envelope(envelope),
            },
        )
        return None
    lote_id = id_ or str(envelope["id"])  # type: ignore[index]  # abrir() já o validou
    if dados.get("lote_id") != lote_id or not RE_LOTE_ID.fullmatch(lote_id):
        log.warning(
            "envelope_recusado", extra={"tarefa": AAD_ENVIAR_LOTE, "codigo": "id_divergente"}
        )
        return None
    banco = dados.get("banco")
    banco = banco if isinstance(banco, str) and RE_BANCO.fullmatch(banco) else None
    impressao = _impressao_lote(dados)

    with ctx.trinco(f"envio:{lote_id}") as obtido:
        if not obtido:
            raise Ocupado(lote_id)
        recibo_bruto = ctx.arquivo.ler(chave_recibo(lote_id))
        if recibo_bruto is not None:
            recibo = json.loads(recibo_bruto)
            if recibo.get("impressao") != impressao:
                log.warning("reenvio_com_conteudo_diferente", extra={"lote_id": lote_id})
            log.info(
                "reentrega_idempotente",
                extra={"lote_id": lote_id, "resultado": recibo["resultado"]["resultado"]},
            )
            mensagem = dict(recibo["resultado"])
        else:
            mensagem = _gravar_recibo(
                ctx,
                _enviar(ctx, dados, lote_id, banco, ultima_tentativa=ultima_tentativa),
                impressao,
            )
    _publicar(ctx, TAREFA_REGISTAR_ENVIO, AAD_REGISTAR_ENVIO, lote_id, mensagem)
    return mensagem


def _enviar(
    ctx: Contexto,
    dados: Mapping[str, Any],
    lote_id: str,
    banco: str | None,
    *,
    ultima_tentativa: bool,
) -> dict[str, Any]:
    """Devolve a mensagem terminal (ainda por gravar). Só levanta para a tarefa repetir."""
    try:
        lote = lote_da_mensagem(dados)
    except LoteInvalido as exc:
        log.error("lote_invalido", extra={"lote_id": lote_id, "codigo": exc.codigo})
        return _mensagem_envio(lote_id, banco, "falhado", exc.codigo)
    ligacao = ctx.bancos.get(lote.banco)
    if ligacao is None:
        log.error("lote_invalido", extra={"lote_id": lote_id, "codigo": "banco_desconhecido"})
        return _mensagem_envio(lote_id, banco, "falhado", "banco_desconhecido")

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
        log.error("lote_invalido", extra={"lote_id": lote_id, "codigo": exc.codigo})
        return _mensagem_envio(lote_id, lote.banco, "falhado", exc.codigo)
    except ErroPgp:
        log.error("pgp_falhou", extra={"lote_id": lote_id})
        return _mensagem_envio(lote_id, lote.banco, "falhado", "pgp_falhou")
    except ErroArquivo as exc:
        if not ultima_tentativa:
            raise
        log.error("arquivo_falhou", extra={"lote_id": lote_id, "codigo": str(exc)})
        return _mensagem_envio(lote_id, lote.banco, "falhado", str(exc))
    conhecido = {"nome": nome, "sha256": sha256(conteudo), "caminho_objeto": caminho}

    adaptador = ligacao.abrir_adaptador()
    try:
        adaptador.enviar(nome, conteudo)
    except EnvioFalhado as exc:
        if not ultima_tentativa:
            raise
        log.error("envio_falhou", extra={"lote_id": lote_id, "codigo": str(exc)})
        return _mensagem_envio(lote_id, lote.banco, "falhado", str(exc), **conhecido)
    except ErroTransporte as exc:
        # Pode estar no banco: não se repete; um Financeiro decide (exceção envio_incerto).
        log.error("envio_incerto", extra={"lote_id": lote_id, "codigo": str(exc)})
        return _mensagem_envio(lote_id, lote.banco, "incerto", str(exc), **conhecido)
    finally:
        adaptador.fechar()

    log.info(
        "lote_enviado",
        extra={"lote_id": lote_id, "banco": lote.banco, "sha256": conhecido["sha256"]},
    )
    return _mensagem_envio(
        lote_id,
        lote.banco,
        "enviado",
        None,
        **conhecido,
        enviado_em=ctx.relogio().isoformat(timespec="seconds"),
    )


# --- retornos e extratos ------------------------------------------------------------------------


def chave_indice(resumo: str) -> str:
    return f"indice/sha256/{resumo}.json"


def _arquivar_recebido(
    ctx: Contexto, banco: str, recebido: datetime, nome: str, conteudo: bytes
) -> str:
    resumo = sha256(conteudo)
    caminho = chave_objeto("retorno", banco, recebido.date(), nome)
    try:
        ctx.arquivo.guardar(caminho, conteudo)
    except ObjetoJaExiste:
        # O banco repetiu o nome com outro conteúdo: guarda-se ao lado, nunca por cima.
        # (O mesmo conteúdo outra vez não levanta: o arquivo ignora-o.)
        caminho = chave_objeto("retorno", banco, recebido.date(), f"{resumo[:16]}_{nome}")
        ctx.arquivo.guardar(caminho, conteudo)
    # Índice pelo sha256, para o `reprocessar`. O primeiro ganha (escrita única).
    indice = {
        "caminho": caminho,
        "banco": banco,
        "nome": nome,
        "recebido_em": recebido.isoformat(timespec="seconds"),
    }
    with contextlib.suppress(ObjetoJaExiste):
        ctx.arquivo.guardar(chave_indice(resumo), json.dumps(indice).encode(), "application/json")
    return caminho


def avaliar_recebido(
    ctx: Contexto,
    ligacao: LigacaoBanco,
    nome: str,
    conteudo: bytes,
    caminho: str,
    recebido_em: str,
) -> tuple[str, str, dict[str, Any]]:
    """Como `_avaliar`, mas uma falha inesperada a ler o ficheiro também o rejeita inteiro
    (`erro_leitura`), em vez de parar a recolha do banco sem aviso (revisão ISO 20022, A1)."""
    try:
        return _avaliar(ctx, ligacao, nome, conteudo, caminho, recebido_em)
    except (ErroArquivo, ErroTransporte):
        raise
    except Exception as exc:
        log.error(
            "leitura_falhou",
            extra={"banco": ligacao.codigo, "sha256": sha256(conteudo), "tipo": type(exc).__name__},
        )
        base: dict[str, Any] = {
            "banco": ligacao.codigo,
            "nome": nome,
            "sha256": sha256(conteudo),
            "caminho_objeto": caminho,
            "recebido_em": recebido_em,
        }
        return _retorno_invalido(ligacao, base, FicheiroInvalido(CodigoErro.ERRO_LEITURA), None)


def _avaliar(
    ctx: Contexto,
    ligacao: LigacaoBanco,
    nome: str,
    conteudo: bytes,
    caminho: str,
    recebido_em: str,
) -> tuple[str, str, dict[str, Any]]:
    """Valida um ficheiro já arquivado. Devolve (tarefa, aad, mensagem por selar).

    Só se confia no cabeçalho (lote, tipo extrato) de um ficheiro com assinatura válida; um
    ficheiro ilegível ou mal assinado vai como `importar_retorno` com `valido: false`.
    """
    resumo = sha256(conteudo)
    base: dict[str, Any] = {
        "banco": ligacao.codigo,
        "nome": nome,
        "sha256": resumo,
        "caminho_objeto": caminho,
        "recebido_em": recebido_em,
    }
    claro: bytes | None = None
    try:
        if len(conteudo) > ctx.tamanho_max_retorno:
            raise FicheiroInvalido(CodigoErro.FICHEIRO_GRANDE)
        claro = ctx.pgp.decifrar_e_verificar(conteudo, ligacao.fingerprint_pgp)
    except FicheiroInvalido as exc:
        return _retorno_invalido(ligacao, base, exc, None)

    if ligacao.formato.e_extrato(claro):
        try:
            extrato = ligacao.formato.ler_extrato(claro, ligacao.codigo)
        except FicheiroInvalido as exc:
            log.error(
                "extrato_rejeitado",
                extra={"banco": ligacao.codigo, "sha256": resumo, "codigo": exc.codigo.value},
            )
            return (
                TAREFA_IMPORTAR_EXTRATO,
                AAD_IMPORTAR_EXTRATO,
                {
                    **base,
                    "valido": False,
                    "erro": exc.codigo.value,
                    "data": None,
                    "saldo_inicial": None,
                    "saldo_final": None,
                    "movimentos": [],
                },
            )
        log.info("extrato_valido", extra={"banco": ligacao.codigo, "sha256": resumo})
        return (
            TAREFA_IMPORTAR_EXTRATO,
            AAD_IMPORTAR_EXTRATO,
            {
                **base,
                "valido": True,
                "erro": None,
                "data": extrato.data.isoformat(),
                "saldo_inicial": extrato.saldo_inicial,
                "saldo_final": extrato.saldo_final,
                "movimentos": [
                    {"referencia": m.referencia, "valor": m.valor} for m in extrato.movimentos
                ],
            },
        )

    try:
        retorno = ligacao.formato.ler_retorno(claro, ligacao.codigo)
    except FicheiroInvalido as exc:
        lote_id = None
        with contextlib.suppress(Exception):  # melhor esforço, mesmo num ficheiro estranho
            lote_id = ligacao.formato.lote_do_retorno(claro)
        return _retorno_invalido(ligacao, base, exc, lote_id)
    log.info(
        "retorno_valido",
        extra={
            "banco": ligacao.codigo,
            "sha256": resumo,
            "lote_id": retorno.lote_id,
            "registos": len(retorno.registos),
        },
    )
    return (
        TAREFA_IMPORTAR_RETORNO,
        AAD_IMPORTAR_RETORNO,
        {
            **base,
            "valido": True,
            "erro": None,
            "lote_id": retorno.lote_id,
            "registos": [
                {
                    "referencia": r.referencia,
                    "estado": r.estado,
                    "valor": r.valor,
                    "motivo": r.motivo,
                }
                for r in retorno.registos
            ],
        },
    )


def _retorno_invalido(
    ligacao: LigacaoBanco, base: dict[str, Any], exc: FicheiroInvalido, lote_id: str | None
) -> tuple[str, str, dict[str, Any]]:
    log.error(
        "retorno_rejeitado",
        extra={"banco": ligacao.codigo, "sha256": base["sha256"], "codigo": exc.codigo.value},
    )
    return (
        TAREFA_IMPORTAR_RETORNO,
        AAD_IMPORTAR_RETORNO,
        {**base, "valido": False, "erro": exc.codigo.value, "lote_id": lote_id, "registos": []},
    )


def processar_retorno(
    ctx: Contexto, ligacao: LigacaoBanco, nome: str, conteudo: bytes
) -> tuple[str, str, dict[str, Any]]:
    """Arquiva tal como chegou e valida. Devolve (tarefa, aad, mensagem por selar)."""
    recebido = ctx.relogio()
    caminho = _arquivar_recebido(ctx, ligacao.codigo, recebido, nome, conteudo)
    return avaliar_recebido(
        ctx, ligacao, nome, conteudo, caminho, recebido.isoformat(timespec="seconds")
    )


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
                try:
                    tarefa, aad, mensagem = processar_retorno(ctx, ligacao, nome, conteudo)
                except (ErroArquivo, ErroTransporte):
                    raise  # a tarefa repete com recuo (M1)
                except Exception as exc:
                    # Um ficheiro não pára a recolha dos seguintes; fica no servidor.
                    log.error("retorno_falhou", extra={"banco": banco, "tipo": type(exc).__name__})
                    continue
                _publicar(ctx, tarefa, aad, str(mensagem["sha256"]), mensagem)
                # Só depois de arquivado e publicado: se cair antes, volta a ser trazido e o
                # backend ignora-o pelo sha256 (TC-09).
                adaptador.marcar_processado(nome)
                publicadas.append(mensagem)
        finally:
            adaptador.fechar()
    return publicadas


def reprocessar(
    ctx: Contexto, *, resumo: str | None = None, caminho: str | None = None
) -> dict[str, Any]:
    """Publica outra vez um ficheiro recebido, a partir do arquivo (M1).

    O backend é idempotente pelo sha256: se a primeira mensagem tiver chegado, esta não tem
    efeito. Levanta `ValueError` se o ficheiro não estiver no arquivo.
    """
    if (resumo is None) == (caminho is None):
        raise ValueError("indicar o sha256 ou o caminho, não os dois")
    if resumo is not None:
        indice = ctx.arquivo.ler(chave_indice(resumo.lower()))
        if indice is None:
            raise ValueError("sha256 desconhecido no arquivo")
        caminho = str(json.loads(indice)["caminho"])
    if caminho is None:  # só para o verificador de tipos
        raise ValueError("caminho em falta")
    partes = caminho.split("/")
    if len(partes) != 5 or partes[0] != "retorno" or partes[1] not in ctx.bancos:
        raise ValueError("caminho tem de ser retorno/<banco>/<aaaa>/<mm>/<nome>")
    conteudo = ctx.arquivo.ler(caminho)
    if conteudo is None:
        raise ValueError("ficheiro inexistente no arquivo")
    resumo_real = sha256(conteudo)
    if resumo is not None and resumo_real != resumo.lower():
        raise ValueError("o conteúdo arquivado não tem o sha256 pedido")
    indice = ctx.arquivo.ler(chave_indice(resumo_real))
    dados_indice = json.loads(indice) if indice is not None else {}
    nome = str(dados_indice.get("nome") or partes[4])
    recebido_em = str(
        dados_indice.get("recebido_em") or ctx.relogio().isoformat(timespec="seconds")
    )
    tarefa, aad, mensagem = avaliar_recebido(
        ctx, ctx.bancos[partes[1]], nome, conteudo, caminho, recebido_em
    )
    _publicar(ctx, tarefa, aad, resumo_real, mensagem)
    log.info("reprocessado", extra={"sha256": resumo_real, "tarefa": tarefa})
    return {"tarefa": tarefa, **mensagem}
