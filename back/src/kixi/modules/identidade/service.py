"""Interface pública do módulo identidade.

Registo, login, 2FA, sessões e papéis (RF-AUT, RF-BKO-07).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

As escritas ficam auditadas pelo trigger da BD (RF-BKO-06); `com_acao` dá-lhes o nome
de negócio. Os códigos e ligações enviados nunca são registados.
"""

import asyncio
import hashlib
import logging
import secrets
import uuid
from collections.abc import Collection
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
from redis.asyncio import Redis
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.cifra import CampoCifrado, cifrar, comparar, decifrar, hash_pesquisa
from kixi.core.contexto import definir_ator
from kixi.core.db import sincronizar_contexto, uuid7
from kixi.core.errors import ErroNegocio
from kixi.core.rede import chave_ip_do_pedido
from kixi.core.security import (
    Papel,
    emitir_token_acesso,
    hash_palavra_passe,
    hash_palavra_passe_async,
    marcar_sessao_revogada,
    verificar_palavra_passe_async,
)
from kixi.modules.auditoria.service import com_acao, registar_evento
from kixi.modules.identidade import domain, otp
from kixi.modules.identidade.models import (
    ContaBancaria,
    ConviteOperador,
    Operador,
    Sessao,
    Utilizador,
)
from kixi.modules.identidade.schemas import (
    DesafioDoisFatores,
    RegistoPedido,
    RegistoResposta,
    Tokens,
)
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.notificacoes.service import Mensageiro, Mensagem
from kixi.modules.onboarding.service import (
    apagar_pedidos_de,
    banco_ativo,
    criar_pedido,
    estado_do_participante,
)
from kixi.modules.parametros.service import ParametrosAutenticacao, parametros_autenticacao

__all__ = [
    "CAMPOS_CIFRADOS",
    "PAPEIS_BANCO",
    "PAPEIS_KIXI",
    "Contactos",
    "ConviteGerado",
    "DadosParticipante",
    "InfoConvite",
    "ResumoOperador",
    "ResumoParticipante",
    "abrir_convite",
    "aceitar_convite",
    "ativos_entre",
    "concluir_login",
    "concluir_recuperacao",
    "confirmar",
    "confirmar_totp_operador",
    "conta_do_participante",
    "conta_principal",
    "conta_principal_mascarada",
    "contactos_de",
    "contagens_participantes",
    "contas_mascaradas",
    "criar_operador",
    "criar_operador_convidado",
    "dados_completos",
    "desativar_operador",
    "email_de_operador",
    "enviar_convite",
    "iniciar_login",
    "limpar_registos_pendentes",
    "listar_operadores",
    "login_operador",
    "mascarar_conta",
    "mudar_papel_operador",
    "nomes_dos_participantes",
    "numeros_de_conta",
    "operadores_a_avisar",
    "operadores_por_ids",
    "pedir_confirmacao",
    "pedir_recuperacao",
    "reativar_operador",
    "reenviar_codigo",
    "registar",
    "renovar_sessao",
    "repor_acesso_operador",
    "resumo_operador",
    "resumos_participantes",
    "revogar_sessoes_do_banco",
    "telefone_de",
    "terminar_sessao",
    "utilizador",
    "validar_operador_novo",
    "validar_papel_do_operador",
    "verificar_email",
    "verificar_telefone",
]

_log = logging.getLogger("kixi.identidade")

OTP_TELEFONE = "verificar_telefone"
OTP_LOGIN = "login_2fa"
OTP_RECUPERAR = "recuperar_palavra_passe"
OTP_CONFIRMAR = "confirmar_operacao"  # step-up: assinar o mandato (revisão S3)
_FINALIDADES_SMS = frozenset({OTP_TELEFONE, OTP_LOGIN, OTP_RECUPERAR, OTP_CONFIRMAR})

# Nomes dos campos no dado associado da cifra (core/cifra.py, RNF-07).
CAMPO_BI = "utilizador.bi"
CAMPO_NIF = "utilizador.nif"
CAMPO_TOTP_UTILIZADOR = "utilizador.totp"  # coluna ainda sem uso (sempre NULL)
CAMPO_CONTA = "conta_bancaria.numero"
CAMPO_TOTP_OPERADOR = "operador.totp"
# As colunas cifradas do módulo, para `python -m kixi.cli recifrar-campos`.
CAMPOS_CIFRADOS = (
    CampoCifrado("utilizador", "bi_cifrado", CAMPO_BI),
    CampoCifrado("utilizador", "nif_cifrado", CAMPO_NIF),
    CampoCifrado("utilizador", "totp_segredo_cifrado", CAMPO_TOTP_UTILIZADOR),
    CampoCifrado("conta_bancaria", "numero_cifrado", CAMPO_CONTA),
    CampoCifrado("operador", "totp_segredo_cifrado", CAMPO_TOTP_OPERADOR),
)


def _agora() -> datetime:
    return datetime.now(UTC)


def _hoje() -> date:
    return datetime.now(ZoneInfo(get_settings().fuso_horario)).date()


def _texto_otp(codigo: str, p: ParametrosAutenticacao) -> str:
    minutos = p.otp_validade_segundos // 60
    return (
        f"Kixi Capital: o seu código é {codigo}. Válido {minutos} minutos. "
        "Não o partilhe com ninguém."
    )


def _aviso_registo_repetido(email: str) -> Mensagem:
    return Mensagem(
        "email",
        email,
        "Tentativa de registo com os seus dados",
        "Alguém tentou criar uma conta na Kixi Capital com dados que já estão associados à "
        "sua conta. Se foi você, entre com a sua palavra-passe ou recupere-a na app. Se não "
        "foi, não precisa de fazer nada.",
    )


def _sms_codigo(telefone: str, codigo: str, p: ParametrosAutenticacao) -> Mensagem:
    return Mensagem("sms", telefone, "Código Kixi Capital", _texto_otp(codigo, p))


async def _enviar_sem_falhar(mensageiro: Mensageiro, mensagem: Mensagem) -> None:
    # A conta já está gravada: se o envio falhar, o participante pede outro código.
    try:
        await mensageiro.enviar(mensagem)
    except Exception:
        _log.warning("falha ao enviar mensagem", extra={"canal": mensagem.canal})


# --- RF-AUT-01, 02, 06: registo ----------------------------------------------------------


async def registar(
    session: AsyncSession,
    redis: Redis,
    mensageiro: Mensageiro,
    pedido: RegistoPedido,
) -> RegistoResposta:
    p = parametros_autenticacao()
    telefone = domain.normalizar_telefone(pedido.telefone)
    bi = domain.normalizar_bi(pedido.bilhete_identidade)
    conta = domain.normalizar_conta(pedido.numero_conta)
    email = domain.normalizar_email(str(pedido.email))
    nif = pedido.nif.strip().upper()
    palavra_passe = pedido.palavra_passe.get_secret_value()

    domain.validar_idade(pedido.data_nascimento, _hoje(), p.idade_minima)
    domain.validar_palavra_passe(
        palavra_passe, p.palavra_passe_min, p.palavra_passe_max, email, telefone, bi
    )
    if not (pedido.aceita_partilha_com_banco and pedido.aceita_debito_autorizado):
        raise ErroNegocio(
            "consentimento_obrigatorio",
            "É preciso aceitar a partilha de dados com o banco e o débito autorizado.",
        )
    if not await banco_ativo(session, pedido.banco_id):
        raise ErroNegocio("banco_invalido", "Escolha um banco da lista.")

    agora = _agora()
    bi_hash = hash_pesquisa(bi, "bi")
    hash_pp = await hash_palavra_passe_async(palavra_passe)  # nos dois caminhos (tempo igual)

    # Dados já usados? Não se diz ao cliente (enumeração, revisão S0 passo 3): responde-se
    # como se a conta tivesse sido criada e avisa-se por e-mail o titular dos dados.
    # Um registo pendente que nunca verificou o telefone deixa de reservar os dados ao fim
    # de `conta_pendente_expira_segundos` (contra ocupar o BI ou o telefone de outra pessoa).
    existentes = (
        await session.scalars(
            select(Utilizador)
            .where(
                or_(
                    Utilizador.email == email,
                    Utilizador.telefone == telefone,
                    Utilizador.bi_hash == bi_hash,
                )
            )
            .with_for_update()
        )
    ).all()
    limite_pendente = agora - timedelta(seconds=p.conta_pendente_expira_segundos)
    titulares = []
    for existente in existentes:
        if existente.telefone_verificado_em is None and existente.criado_em < limite_pendente:
            async with com_acao(session, "expirar_registo_pendente"):
                await _apagar_registo_pendente(session, existente)
        else:
            titulares.append(existente.email)
    if titulares:
        await session.commit()
        for destino in set(titulares):
            await _enviar_sem_falhar(mensageiro, _aviso_registo_repetido(destino))
        desafio = await otp.emitir_falso(redis, OTP_TELEFONE, p)
        return RegistoResposta(
            utilizador_id=uuid7(),
            desafio_id=uuid.UUID(desafio),
            reenviar_em_segundos=p.otp_reenvio_segundos,
        )

    # O id nasce aqui e não no flush: entra no dado associado da cifra (RNF-07).
    utilizador_id = uuid7()
    utilizador = Utilizador(
        id=utilizador_id,
        nome_completo=pedido.nome_completo.strip(),
        data_nascimento=pedido.data_nascimento,
        bi_cifrado=cifrar(bi, CAMPO_BI, id_linha=utilizador_id),
        bi_hash=bi_hash,
        nif_cifrado=cifrar(nif, CAMPO_NIF, id_linha=utilizador_id),
        telefone=telefone,
        email=email,
        hash_palavra_passe=hash_pp,
        estado="pendente",
        tentativas_falhadas=0,
        termos_versao=pedido.aceita_termos_versao,
        termos_aceites_em=agora,
        consentimento_partilha_banco_em=agora,
        consentimento_debito_em=agora,
    )
    async with com_acao(session, "registar_participante"):
        session.add(utilizador)
        await session.flush()
        conta_id = uuid7()
        conta_bancaria = ContaBancaria(
            id=conta_id,
            utilizador_id=utilizador.id,
            banco_id=pedido.banco_id,
            numero_cifrado=cifrar(conta, CAMPO_CONTA, id_linha=conta_id),
            numero_hash=hash_pesquisa(conta, "conta"),
            principal=True,
        )
        session.add(conta_bancaria)
        # O pedido de validação (RF-ONB-01) só nasce quando o telefone for verificado:
        # assim ninguém põe dados de terceiros na fila do banco (revisão de segurança S1).
    # Só dois registos em simultâneo com os mesmos dados chegam aqui com IntegrityError:
    # 409 genérico (errors.py), sem dizer qual dos campos já existe.
    await session.commit()

    emitido = await otp.emitir(redis, OTP_TELEFONE, str(utilizador.id), p)
    await _enviar_sem_falhar(mensageiro, _sms_codigo(telefone, emitido.codigo, p))
    await _enviar_ligacao_email(redis, mensageiro, utilizador.id, email, p)
    return RegistoResposta(
        utilizador_id=utilizador.id,
        desafio_id=uuid.UUID(emitido.desafio_id),
        reenviar_em_segundos=p.otp_reenvio_segundos,
    )


async def _apagar_registo_pendente(session: AsyncSession, utilizador: Utilizador) -> None:
    """Um registo que nunca verificou o telefone (sem sessões, mandatos nem movimentos)."""
    await apagar_pedidos_de(session, utilizador.id)
    await session.execute(delete(ContaBancaria).where(ContaBancaria.utilizador_id == utilizador.id))
    await session.delete(utilizador)


async def limpar_registos_pendentes(session: AsyncSession, agora: datetime | None = None) -> int:
    """RNF-13 (minimização; revisão S0 passo 3): apaga os registos pendentes com mais de
    `conta_pendente_expira_segundos` (24 h), com os dados cifrados e a conta bancária. Job
    periódico (`kixi.identidade.limpar_registos_pendentes`).

    Idempotente: só apaga o que ainda está pendente e expirado, e repetir não faz nada. Cada
    apagamento fica auditado pelo trigger (`expirar_registo_pendente`, sem dados pessoais) e
    corre num SAVEPOINT: um registo que já tenha dependências (não devia) fica, com um aviso
    no log, e não impede os outros. Faz commit."""
    p = parametros_autenticacao()
    limite = (agora or _agora()) - timedelta(seconds=p.conta_pendente_expira_segundos)
    expirado = (
        Utilizador.estado == "pendente",
        Utilizador.telefone_verificado_em.is_(None),
        Utilizador.criado_em < limite,
    )
    candidatos = (
        await session.scalars(
            select(Utilizador)
            .where(*expirado)
            .order_by(Utilizador.criado_em, Utilizador.id)
            .limit(p.limpeza_pendentes_por_execucao)
            # Um registo a ser tratado noutra transação (ex.: o mesmo BI a registar-se agora,
            # ou outro worker) fica para a próxima execução.
            .with_for_update(skip_locked=True)
        )
    ).all()
    apagados = 0
    for utilizador in candidatos:
        utilizador_id = utilizador.id
        try:
            async with (
                session.begin_nested(),
                com_acao(session, "expirar_registo_pendente"),
            ):
                await _apagar_registo_pendente(session, utilizador)
        except IntegrityError:
            _log.warning("registo_pendente_por_apagar", extra={"utilizador_id": str(utilizador_id)})
            continue
        apagados += 1
    if apagados:
        await registar_evento(
            session, "limpar_registos_pendentes", "utilizador", "lote", {"apagados": apagados}
        )
    await session.commit()
    return apagados


async def verificar_telefone(
    session: AsyncSession, redis: Redis, desafio_id: uuid.UUID, codigo: str
) -> None:
    sujeito = await otp.verificar(
        redis, str(desafio_id), OTP_TELEFONE, codigo, parametros_autenticacao()
    )
    utilizador = await session.get(Utilizador, uuid.UUID(sujeito), with_for_update=True)
    if utilizador is None:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    async with com_acao(session, "verificar_telefone"):
        utilizador.telefone_verificado_em = _agora()
        if utilizador.estado == "pendente":
            utilizador.estado = "ativo"
        await _garantir_pedido_validacao(session, utilizador.id)
    await session.commit()


async def reenviar_codigo(
    session: AsyncSession, redis: Redis, mensageiro: Mensageiro, desafio_id: uuid.UUID
) -> int:
    """Mockup 03, "Reenviar código": serve a verificação do telefone, o 2FA do login e a
    recuperação da palavra-passe. Um desafio inexistente dá o mesmo erro que um código errado."""
    p = parametros_autenticacao()
    finalidade = await otp.finalidade_do_desafio(redis, str(desafio_id))
    if finalidade not in _FINALIDADES_SMS:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    emitido = await otp.reemitir(redis, str(desafio_id), finalidade, p)
    if emitido.falso:
        return p.otp_reenvio_segundos
    utilizador = await session.get(Utilizador, uuid.UUID(emitido.sujeito))
    if utilizador is not None:
        await _enviar_sem_falhar(mensageiro, _sms_codigo(utilizador.telefone, emitido.codigo, p))
    return p.otp_reenvio_segundos


# --- Confirmação de operações sensíveis (step-up, ASVS V4.3) --------------------------------


async def pedir_confirmacao(
    session: AsyncSession, redis: Redis, mensageiro: Mensageiro, utilizador_id: uuid.UUID
) -> tuple[uuid.UUID, int]:
    """Código SMS para confirmar uma operação já com sessão (o mandato de débito, RF-CAN-07).
    Devolve (desafio, segundos até poder reenviar). Mesmas quotas e tentativas do 2FA."""
    p = parametros_autenticacao()
    utilizador = await session.get(Utilizador, utilizador_id)
    if utilizador is None:
        raise ErroNegocio("nao_encontrado", "Utilizador não encontrado.", status=404)
    emitido = await otp.emitir(redis, OTP_CONFIRMAR, str(utilizador.id), p)
    await _enviar_sem_falhar(mensageiro, _sms_codigo(utilizador.telefone, emitido.codigo, p))
    return uuid.UUID(emitido.desafio_id), p.otp_reenvio_segundos


async def confirmar(
    redis: Redis, utilizador_id: uuid.UUID, desafio_id: uuid.UUID, codigo: str
) -> None:
    """Consome o código; o desafio tem de ser do próprio utilizador."""
    sujeito = await otp.verificar(
        redis, str(desafio_id), OTP_CONFIRMAR, codigo, parametros_autenticacao()
    )
    if sujeito != str(utilizador_id):
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)


async def _garantir_pedido_validacao(session: AsyncSession, utilizador_id: uuid.UUID) -> None:
    """RF-ONB-01: com o telefone verificado, o pedido segue para o banco da conta
    principal. Só uma vez: as seguintes são revalidações pedidas pelo banco."""
    if await estado_do_participante(session, utilizador_id) is not None:
        return
    conta = await session.scalar(
        select(ContaBancaria).where(
            ContaBancaria.utilizador_id == utilizador_id, ContaBancaria.principal.is_(True)
        )
    )
    if conta is not None:
        await criar_pedido(
            session,
            utilizador_id=utilizador_id,
            banco_id=conta.banco_id,
            conta_bancaria_id=conta.id,
        )


# --- RF-AUT-02: e-mail verificado por ligação --------------------------------------------


def _chave_email(token: str) -> str:
    # O token tem 256 bits aleatórios: SHA-256 chega e o token nunca fica em claro.
    return f"verificar_email:{hashlib.sha256(token.encode()).hexdigest()}"


async def _enviar_ligacao_email(
    redis: Redis,
    mensageiro: Mensageiro,
    utilizador_id: uuid.UUID,
    email: str,
    p: ParametrosAutenticacao,
) -> None:
    token = secrets.token_urlsafe(32)
    await redis.set(_chave_email(token), str(utilizador_id), ex=p.email_ligacao_validade_segundos)
    # No fragmento (#): o token não chega aos logs do servidor web; a app lê-o e chama a API.
    ligacao = f"{get_settings().url_app}/verificar-email#token={token}"
    horas = p.email_ligacao_validade_segundos // 3600
    await _enviar_sem_falhar(
        mensageiro,
        Mensagem(
            "email",
            email,
            "Confirme o seu e-mail na Kixi Capital",
            f"Olá,\n\nPara confirmar o seu e-mail, abra esta ligação (válida {horas} horas):\n"
            f"{ligacao}\n\nSe não criou uma conta na Kixi Capital, ignore esta mensagem.",
        ),
    )


async def verificar_email(session: AsyncSession, redis: Redis, token: str) -> None:
    sujeito = await redis.getdel(_chave_email(token))
    if sujeito is None:
        raise ErroNegocio("ligacao_invalida", "Ligação inválida ou expirada.", status=400)
    utilizador = await session.scalar(
        select(Utilizador).where(Utilizador.id == uuid.UUID(sujeito)).with_for_update()
    )
    if utilizador is None:
        raise ErroNegocio("ligacao_invalida", "Ligação inválida ou expirada.", status=400)
    async with com_acao(session, "verificar_email"):
        utilizador.email_verificado_em = _agora()
    await session.commit()


# --- RF-AUT-03, 05: login com 2FA e bloqueio ---------------------------------------------

# Hash de uma palavra-passe que ninguém tem: verifica-se contra ele quando a conta não
# existe, para a resposta demorar o mesmo e não revelar que contas existem.
_HASH_FALSO = hash_palavra_passe(secrets.token_urlsafe(24))


def _credenciais_invalidas() -> ErroNegocio:
    return ErroNegocio("credenciais_invalidas", "Credenciais inválidas.", status=401)


def _conta_bloqueada(segundos: int) -> ErroNegocio:
    # A mesma resposta para o bloqueio do par (conta, IP) e para o da conta: quem tenta não
    # fica a saber qual dos dois apanhou.
    return ErroNegocio(
        "conta_bloqueada",
        "Conta bloqueada temporariamente por tentativas falhadas. Tente mais tarde.",
        status=423,
        cabecalhos={"Retry-After": str(max(segundos, 1))},
    )


# RNF-09, TC-18 (revisão S0 passo 3): as falhas contam-se por (conta, IP), em Redis, com
# janela. Cinco falhas do mesmo IP bloqueiam só esse par; um teto mais alto, de qualquer
# IP, bloqueia a conta inteira (`bloqueado_ate`, na BD e auditado). O IP entra nas chaves só
# como HMAC, e um IPv6 pelo prefixo /64 (RNF-13; M1, revisão S6); a conta, pelo id.
# B1 (revisão S6): um identificador que não existe tem o mesmo atraso e o mesmo bloqueio
# por IP (a chave é o HMAC do identificador), para o tempo e o 423 não revelarem contas.
_FALHAS_PAR = "login_falhas:{conta}:{ip}"
_BLOQUEIO_PAR = "login_bloqueio:{conta}:{ip}"
_FALHAS_CONTA = "login_falhas_conta:{conta}"

# B2 (revisão S6): contar as falhas e gravar o bloqueio do par numa só operação atómica,
# antes do commit da BD: o pedido seguinte, mesmo em paralelo, já vê o bloqueio.
# KEYS: falhas do par, falhas da conta, bloqueio do par.
# ARGV: janela do par (= bloqueio), janela da conta, máximo do par, máximo da conta.
# Devolve {falhas do par, falhas da conta}.
_LUA_FALHA = """
local par = redis.call('INCR', KEYS[1])
if par == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
local conta = redis.call('INCR', KEYS[2])
if conta == 1 then redis.call('EXPIRE', KEYS[2], ARGV[2]) end
if conta >= tonumber(ARGV[4]) then
  redis.call('DEL', KEYS[1], KEYS[2])
elseif par >= tonumber(ARGV[3]) then
  redis.call('SET', KEYS[3], 1, 'EX', ARGV[1])
  redis.call('DEL', KEYS[1])
end
return {par, conta}
"""

# Espera depois de uma falha (atraso progressivo). Os testes trocam-na.
_esperar = asyncio.sleep


def _chave_conta(conta: Utilizador | Operador) -> str:
    return f"{'o' if isinstance(conta, Operador) else 'u'}:{conta.id}"


def _chave_desconhecido(tipo: str, identificador: str) -> str:
    """A "conta" de um identificador que não existe: HMAC do identificador normalizado."""
    normalizado = identificador.strip().lower()
    if "@" not in normalizado:
        with suppress(ErroNegocio):
            normalizado = domain.normalizar_telefone(normalizado)
    return f"x{tipo}:{hash_pesquisa(normalizado, 'login_desconhecido')[:32]}"


def _ip_do_pedido() -> str:
    return chave_ip_do_pedido(parametros_autenticacao().ip_prefixo_v6)


async def _bloqueio_do_par(redis: Redis, conta_chave: str) -> None:
    restante = await redis.ttl(_BLOQUEIO_PAR.format(conta=conta_chave, ip=_ip_do_pedido()))
    if restante > 0:
        raise _conta_bloqueada(restante)


async def _verificar_bloqueio(redis: Redis, conta: Utilizador | Operador) -> None:
    """423 se a conta estiver bloqueada (teto por conta) ou se este IP estiver bloqueado
    para ela (RF-AUT-05)."""
    agora = _agora()
    if conta.bloqueado_ate is not None and conta.bloqueado_ate > agora:
        raise _conta_bloqueada(int((conta.bloqueado_ate - agora).total_seconds()))
    await _bloqueio_do_par(redis, _chave_conta(conta))


async def _contar_falha(
    redis: Redis, conta_chave: str, p: ParametrosAutenticacao, max_conta: int
) -> tuple[int, int]:
    ip = _ip_do_pedido()
    # redis-py tipa os comandos de redis.asyncio como "Awaitable[T] | T" (redis-py #3169).
    resultado = await redis.eval(  # type: ignore[misc]
        _LUA_FALHA,
        3,
        _FALHAS_PAR.format(conta=conta_chave, ip=ip),
        _FALHAS_CONTA.format(conta=conta_chave),
        _BLOQUEIO_PAR.format(conta=conta_chave, ip=ip),
        str(p.login_bloqueio_segundos),
        str(p.login_janela_conta_segundos),
        str(p.login_max_tentativas),
        str(max_conta),
    )
    falhas_par, falhas_conta = resultado
    return int(falhas_par), int(falhas_conta)


async def _esperar_depois_da_falha(falhas_par: int, p: ParametrosAutenticacao) -> None:
    await _esperar(
        domain.atraso_progressivo(falhas_par, p.login_atraso_base_ms, p.login_atraso_max_ms)
    )


async def _falha_desconhecido(
    session: AsyncSession,
    redis: Redis,
    tipo: str,
    identificador: str,
    p: ParametrosAutenticacao,
) -> ErroNegocio:
    """B1: credenciais de uma conta que não existe. Mesmo atraso e mesmo bloqueio por IP
    que uma conta real (sem teto por conta, que não tem titular a proteger). Auditado como
    `login_falhado` de "desconhecido". Faz commit. Devolve o erro a lançar."""
    chave = _chave_desconhecido(tipo, identificador)
    falhas_par, _ = await _contar_falha(redis, chave, p, max_conta=2**31)
    entidade = "operador" if tipo == "o" else "utilizador"
    await registar_evento(session, "login_falhado", entidade, "desconhecido")
    await session.commit()
    if falhas_par >= p.login_max_tentativas:
        return _conta_bloqueada(p.login_bloqueio_segundos)
    await _esperar_depois_da_falha(falhas_par, p)
    return _credenciais_invalidas()


async def _registar_falha(
    session: AsyncSession, redis: Redis, conta: Utilizador | Operador, p: ParametrosAutenticacao
) -> ErroNegocio | None:
    """Conta uma falha (palavra-passe ou código) para o par (conta, IP) e para a conta.
    Devolve o erro de bloqueio a lançar (à 5.ª do mesmo IP, ou ao teto da conta) ou None,
    depois do atraso progressivo. Faz commit: a falha fica registada (e auditada como
    `login_falhado`) mesmo que o pedido termine em erro. O bloqueio do par já está gravado
    no Redis antes do commit (B2)."""
    falhas_par, falhas_conta = await _contar_falha(
        redis, _chave_conta(conta), p, p.login_max_falhas_conta
    )
    bloqueia_conta = falhas_conta >= p.login_max_falhas_conta
    bloqueia_par = falhas_par >= p.login_max_tentativas

    async with com_acao(session, "login_falhado"):
        conta.tentativas_falhadas += 1  # desde o último login certo (informativo)
        if bloqueia_conta:
            conta.bloqueado_ate = _agora() + timedelta(seconds=p.login_bloqueio_segundos)
            conta.tentativas_falhadas = 0
    if bloqueia_par and not bloqueia_conta:
        # O bloqueio do par não escreve na BD; fica auditado aqui (o IP vai na coluna `ip`).
        await registar_evento(
            session,
            "bloquear_login",
            "operador" if isinstance(conta, Operador) else "utilizador",
            str(conta.id),
            {"ambito": "conta_ip", "segundos": p.login_bloqueio_segundos},
        )
    await session.commit()

    if bloqueia_conta or bloqueia_par:
        return _conta_bloqueada(p.login_bloqueio_segundos)
    await _esperar_depois_da_falha(falhas_par, p)
    return None


async def _limpar_falhas(redis: Redis, conta: Utilizador | Operador) -> None:
    """Depois de um login certo, as falhas deste IP deixam de contar. O teto da conta
    continua até acabar a janela (um ataque distribuído não se reinicia com o login do
    titular)."""
    await redis.delete(_FALHAS_PAR.format(conta=_chave_conta(conta), ip=_ip_do_pedido()))


async def _procurar_utilizador(session: AsyncSession, identificador: str) -> Utilizador | None:
    identificador = identificador.strip()
    if "@" in identificador:
        condicao = Utilizador.email == domain.normalizar_email(identificador)
    else:
        try:
            condicao = Utilizador.telefone == domain.normalizar_telefone(identificador)
        except ErroNegocio:
            return None
    return await session.scalar(select(Utilizador).where(condicao).with_for_update())


async def iniciar_login(
    session: AsyncSession,
    redis: Redis,
    mensageiro: Mensageiro,
    identificador: str,
    palavra_passe: str,
) -> DesafioDoisFatores:
    """1.º passo: palavra-passe. Se estiver certa, envia o código por SMS (2FA obrigatório).
    O contador de falhas só volta a zero quando o 2.º passo também estiver certo."""
    p = parametros_autenticacao()
    utilizador = await _procurar_utilizador(session, identificador)
    if utilizador is None:
        await _bloqueio_do_par(redis, _chave_desconhecido("u", identificador))
        await verificar_palavra_passe_async(_HASH_FALSO, palavra_passe)
        raise await _falha_desconhecido(session, redis, "u", identificador, p)
    await _verificar_bloqueio(redis, utilizador)
    if utilizador.estado == "suspenso" or not await verificar_palavra_passe_async(
        utilizador.hash_palavra_passe, palavra_passe
    ):
        if bloqueio := await _registar_falha(session, redis, utilizador, p):
            raise bloqueio
        raise _credenciais_invalidas()

    await session.commit()  # liberta o bloqueio da linha
    emitido = await otp.emitir(redis, OTP_LOGIN, str(utilizador.id), p)
    await _enviar_sem_falhar(mensageiro, _sms_codigo(utilizador.telefone, emitido.codigo, p))
    return DesafioDoisFatores(
        desafio_id=uuid.UUID(emitido.desafio_id),
        metodo="sms",
        reenviar_em_segundos=p.otp_reenvio_segundos,
    )


async def concluir_login(
    session: AsyncSession, redis: Redis, desafio_id: uuid.UUID, codigo: str
) -> Tokens:
    """2.º passo: código SMS. Um código errado conta para o bloqueio (mockup 03). Como o
    código chegou ao telefone, um participante ainda por verificar fica verificado."""
    p = parametros_autenticacao()
    sujeito = await otp.sujeito_do_desafio(redis, str(desafio_id), OTP_LOGIN)
    if sujeito is None:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    utilizador = await session.get(Utilizador, uuid.UUID(sujeito), with_for_update=True)
    if utilizador is None or utilizador.estado == "suspenso":
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    await _verificar_bloqueio(redis, utilizador)
    try:
        await otp.verificar(redis, str(desafio_id), OTP_LOGIN, codigo, p)
    except ErroNegocio:
        if bloqueio := await _registar_falha(session, redis, utilizador, p):
            raise bloqueio from None
        raise

    definir_ator(f"{Papel.PARTICIPANTE.value}:{utilizador.id}")
    await sincronizar_contexto(session)
    await _limpar_falhas(redis, utilizador)
    async with com_acao(session, "login"):
        utilizador.tentativas_falhadas = 0
        utilizador.bloqueado_ate = None
        if utilizador.telefone_verificado_em is None:
            utilizador.telefone_verificado_em = _agora()
        if utilizador.estado == "pendente":
            utilizador.estado = "ativo"
        await _garantir_pedido_validacao(session, utilizador.id)
        tokens = await _abrir_sessao(session, Papel.PARTICIPANTE, utilizador_id=utilizador.id)
    await session.commit()
    return tokens


# --- RNF-08: sessões, rotação do refresh token e logout ----------------------------------


def _hash_refresh(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _abrir_sessao(
    session: AsyncSession,
    papel: Papel,
    *,
    utilizador_id: uuid.UUID | None = None,
    operador_id: uuid.UUID | None = None,
    banco_id: uuid.UUID | None = None,
    familia_id: uuid.UUID | None = None,
    expira_em: datetime | None = None,
) -> Tokens:
    """Abre uma sessão. O prazo conta desde o login e não se renova nas rotações (M3 da
    revisão S0 passo 3): 7 dias para participantes, 12 h para operadores (a confirmar)."""
    settings = get_settings()
    refresh = secrets.token_urlsafe(32)
    familia = familia_id or uuid7()
    if expira_em is None:
        duracao = (
            timedelta(seconds=parametros_autenticacao().sessao_operador_segundos)
            if operador_id is not None
            else timedelta(days=settings.jwt_dias_refresh)
        )
        expira_em = _agora() + duracao
    session.add(
        Sessao(
            utilizador_id=utilizador_id,
            operador_id=operador_id,
            familia_id=familia,
            refresh_hash=_hash_refresh(refresh),
            expira_em=expira_em,
        )
    )
    await session.flush()
    sujeito = str(utilizador_id or operador_id)
    acesso = emitir_token_acesso(
        sujeito, papel, str(banco_id) if banco_id else None, sessao_id=str(familia)
    )
    return Tokens.emitir(
        access_token=acesso,
        refresh_token=refresh,
        expira_em_segundos=settings.jwt_minutos_acesso * 60,
        sessao_expira_em=expira_em,
    )


def _sessao_invalida() -> ErroNegocio:
    return ErroNegocio("sessao_invalida", "Sessão inválida ou expirada.", status=401)


def _exigir_papel_da_app(papel: Papel, papeis_permitidos: Collection[Papel] | None) -> None:
    """Revisão de segurança pós-S6 (A1): cada app web só abre, renova ou termina sessões dos
    seus papéis (None = app móvel, sem restrição). Não mexe na sessão."""
    if papeis_permitidos is not None and papel not in papeis_permitidos:
        raise ErroNegocio(
            "origem_invalida", "Esta sessão não pertence a esta aplicação.", status=403
        )


async def _revogar_familia(session: AsyncSession, redis: Redis, familia_id: uuid.UUID) -> None:
    await marcar_sessao_revogada(redis, str(familia_id))
    await session.execute(
        update(Sessao)
        .where(Sessao.familia_id == familia_id, Sessao.revogada_em.is_(None))
        .values(revogada_em=_agora())
    )
    # Revisão S5 (B1): os telemóveis registados nesta sessão deixam de receber push.
    await notificacoes.remover_dispositivos_da_sessao(session, familia_id)


async def renovar_sessao(
    session: AsyncSession,
    redis: Redis,
    refresh_token: str,
    papeis_permitidos: Collection[Papel] | None = None,
) -> Tokens:
    """Troca o refresh token por um novo (rotação). Reutilizar um token já trocado é sinal
    de roubo: revoga a família inteira e obriga a novo login. Com `papeis_permitidos` (app
    web), uma sessão de outro papel é recusada (403) sem rodar nem revogar."""
    atual = await session.scalar(
        select(Sessao).where(Sessao.refresh_hash == _hash_refresh(refresh_token)).with_for_update()
    )
    if atual is None:
        raise _sessao_invalida()
    if atual.revogada_em is not None:
        async with com_acao(session, "sessao_reutilizada"):
            await _revogar_familia(session, redis, atual.familia_id)
        await session.commit()
        raise _sessao_invalida()
    if atual.expira_em <= _agora():
        raise _sessao_invalida()

    if atual.utilizador_id is not None:
        utilizador = await session.get(Utilizador, atual.utilizador_id)
        if utilizador is None or utilizador.estado == "suspenso":
            raise _sessao_invalida()
        papel, banco_id = Papel.PARTICIPANTE, None
        definir_ator(f"{papel.value}:{atual.utilizador_id}")
    else:
        operador = await session.get(Operador, atual.operador_id)
        if (
            operador is None
            or not operador.ativo
            or operador.ativado_em is None
            or (operador.banco_id is not None and not await banco_ativo(session, operador.banco_id))
        ):
            raise _sessao_invalida()
        papel, banco_id = Papel(operador.papel), operador.banco_id
        definir_ator(f"{papel.value}:{operador.id}")
    _exigir_papel_da_app(papel, papeis_permitidos)
    await sincronizar_contexto(session)

    async with com_acao(session, "renovar_sessao"):
        atual.revogada_em = _agora()
        tokens = await _abrir_sessao(
            session,
            papel,
            utilizador_id=atual.utilizador_id,
            operador_id=atual.operador_id,
            banco_id=banco_id,
            familia_id=atual.familia_id,
            expira_em=atual.expira_em,
        )
    await session.commit()
    return tokens


async def terminar_sessao(
    session: AsyncSession,
    redis: Redis,
    refresh_token: str,
    papeis_permitidos: Collection[Papel] | None = None,
) -> None:
    """Logout (mockup 16, "Terminar sessão"). Idempotente: um token desconhecido não dá erro.
    Com `papeis_permitidos` (app web), uma sessão de outro papel é recusada (403)."""
    atual = await session.scalar(
        select(Sessao).where(Sessao.refresh_hash == _hash_refresh(refresh_token))
    )
    if atual is not None and papeis_permitidos is not None:
        if atual.utilizador_id is not None:
            papel = Papel.PARTICIPANTE
        else:
            operador = await session.get(Operador, atual.operador_id)
            papel = Papel(operador.papel) if operador is not None else None
        if papel is not None:
            _exigir_papel_da_app(papel, papeis_permitidos)
    if atual is not None:
        async with com_acao(session, "terminar_sessao"):
            await _revogar_familia(session, redis, atual.familia_id)
        await session.commit()


# --- RF-BKO-07, TC-19: operadores com TOTP obrigatório ------------------------------------


async def login_operador(
    session: AsyncSession,
    redis: Redis,
    email: str,
    palavra_passe: str,
    codigo_totp: str,
    papeis_permitidos: Collection[Papel] | None = None,
) -> Tokens:
    """Mockup B01: palavra-passe e código TOTP no mesmo passo. Sem código certo não entra
    (TC-19). Cada código só serve uma vez (proteção contra repetição). Com
    `papeis_permitidos` (app web), um operador de outra app é recusado (403) sem sessão."""
    p = parametros_autenticacao()
    operador = await session.scalar(
        select(Operador).where(Operador.email == domain.normalizar_email(email)).with_for_update()
    )
    if operador is None:
        await _bloqueio_do_par(redis, _chave_desconhecido("o", email))
        await verificar_palavra_passe_async(_HASH_FALSO, palavra_passe)
        raise await _falha_desconhecido(session, redis, "o", email, p)
    await _verificar_bloqueio(redis, operador)

    segredo = decifrar(operador.totp_segredo_cifrado, CAMPO_TOTP_OPERADOR, id_linha=operador.id)
    palavra_passe_certa = await verificar_palavra_passe_async(
        operador.hash_palavra_passe, palavra_passe
    )
    passo = _passo_totp(segredo, codigo_totp)
    ativo = (
        operador.ativo
        and operador.ativado_em is not None  # convidado: ainda não
        and (operador.banco_id is None or await banco_ativo(session, operador.banco_id))
    )
    if not (ativo and palavra_passe_certa and passo is not None):
        if bloqueio := await _registar_falha(session, redis, operador, p):
            raise bloqueio
        raise _credenciais_invalidas()
    if not await _passo_totp_novo(redis, operador.id, passo):
        if bloqueio := await _registar_falha(session, redis, operador, p):
            raise bloqueio
        raise _credenciais_invalidas()

    papel = Papel(operador.papel)
    _exigir_papel_da_app(papel, papeis_permitidos)
    definir_ator(f"{papel.value}:{operador.id}")
    await sincronizar_contexto(session)
    await _limpar_falhas(redis, operador)
    async with com_acao(session, "login"):
        operador.tentativas_falhadas = 0
        operador.bloqueado_ate = None
        tokens = await _abrir_sessao(
            session, papel, operador_id=operador.id, banco_id=operador.banco_id
        )
    await session.commit()
    return tokens


def _passo_totp(segredo: str, codigo: str) -> int | None:
    """O passo de 30 s a que o código pertence (o atual, o anterior ou o seguinte)."""
    totp = pyotp.TOTP(segredo)
    agora = _agora()
    for desvio in (-1, 0, 1):
        instante = agora + timedelta(seconds=desvio * totp.interval)
        if comparar(totp.at(instante), codigo):
            return int(totp.timecode(instante))
    return None


async def _passo_totp_novo(redis: Redis, operador_id: uuid.UUID, passo: int) -> bool:
    """ASVS V2.8.4: cada passo só serve uma vez, e nunca um passo anterior ao último aceite."""
    chave = f"totp_ultimo_passo:{operador_id}"
    ultimo = await redis.get(chave)
    if ultimo is not None and passo <= int(ultimo):
        return False
    # SET NX por passo: dois pedidos em simultâneo com o mesmo código não passam os dois.
    if not await redis.set(f"totp_passo:{operador_id}:{passo}", 1, ex=120, nx=True):
        return False
    await redis.set(chave, passo, ex=120)
    return True


async def confirmar_totp_operador(
    session: AsyncSession, redis: Redis, operador_id: uuid.UUID, codigo_totp: str
) -> None:
    """Step-up dos operadores (ASVS V4.3): um código TOTP novo para confirmar uma operação
    crítica já com sessão (aprovar um lote, RF-LIQ-04). O mesmo controlo de repetição do
    login: o passo usado para entrar, ou noutra aprovação, não serve outra vez. As falhas
    contam para o bloqueio da conta (RF-AUT-05). Faz commit só quando falha."""
    p = parametros_autenticacao()
    operador = await session.scalar(
        select(Operador).where(Operador.id == operador_id).with_for_update()
    )
    if operador is None or not operador.ativo:
        raise ErroNegocio("sem_permissao", "Operador inativo.", status=403)
    await _verificar_bloqueio(redis, operador)
    segredo = decifrar(operador.totp_segredo_cifrado, CAMPO_TOTP_OPERADOR, id_linha=operador.id)
    passo = _passo_totp(segredo, codigo_totp)
    if passo is None or not await _passo_totp_novo(redis, operador.id, passo):
        if bloqueio := await _registar_falha(session, redis, operador, p):
            raise bloqueio
        raise ErroNegocio("codigo_invalido", "Código de autenticação inválido.", status=400)


PAPEIS_BANCO = frozenset({Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR})
PAPEIS_KIXI = frozenset({Papel.KIXI_OPERADOR, Papel.KIXI_FINANCEIRO, Papel.KIXI_COMPLIANCE})
_PAPEIS_BANCO, _PAPEIS_KIXI = PAPEIS_BANCO, PAPEIS_KIXI


async def criar_operador(
    session: AsyncSession,
    *,
    nome: str,
    email: str,
    papel: Papel,
    palavra_passe: str,
    banco_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, str]:
    """Cria um operador e devolve (id, URI otpauth para a app de autenticação). Usado pelo
    comando `python -m kixi.cli criar-operador`; a gestão no backoffice fica para depois."""
    p = parametros_autenticacao()
    if papel in _PAPEIS_BANCO and banco_id is None:
        raise ErroNegocio("banco_obrigatorio", "Um operador de banco precisa do banco.")
    if papel in _PAPEIS_KIXI and banco_id is not None:
        raise ErroNegocio("banco_proibido", "Um operador da Kixi não pertence a um banco.")
    if papel not in _PAPEIS_BANCO | _PAPEIS_KIXI:
        raise ErroNegocio("papel_invalido", "Papel de operador inválido.")
    email = domain.normalizar_email(email)
    domain.validar_palavra_passe(palavra_passe, p.palavra_passe_min, p.palavra_passe_max, email)

    segredo = pyotp.random_base32()
    operador_id = uuid7()  # antes do flush: entra no dado associado da cifra
    operador = Operador(
        id=operador_id,
        nome=nome.strip(),
        email=email,
        papel=papel.value,
        banco_id=banco_id,
        hash_palavra_passe=await hash_palavra_passe_async(palavra_passe),
        totp_segredo_cifrado=cifrar(segredo, CAMPO_TOTP_OPERADOR, id_linha=operador_id),
        ativo=True,
        tentativas_falhadas=0,
    )
    operador.ativado_em = _agora()  # pela CLI, quem cria entrega o URI: já fica ativo
    async with com_acao(session, "criar_operador"):
        session.add(operador)
    await session.commit()
    uri = pyotp.TOTP(segredo).provisioning_uri(name=email, issuer_name="Kixi Capital")
    return operador.id, uri


# --- RF-BKO-07: gestão dos operadores no backoffice (convite por e-mail) --------------------
#
# As alterações chegam aqui já aprovadas por um segundo operador Kixi (módulo
# `administracao`). Estas funções não fazem commit: a decisão da proposta e a alteração
# ficam na mesma transação. O e-mail do convite envia-se depois do commit (`enviar_convite`).


@dataclass(frozen=True, slots=True)
class ResumoOperador:
    id: uuid.UUID
    nome: str
    email: str
    papel: str
    banco_id: uuid.UUID | None
    ativo: bool
    ativado_em: datetime | None
    bloqueado_ate: datetime | None
    convite_expira_em: datetime | None  # convite por aceitar, se houver


@dataclass(frozen=True, slots=True)
class ConviteGerado:
    """Para enviar por e-mail depois do commit. O token só existe aqui (na BD, o hash)."""

    email: str
    nome: str
    ligacao: str
    expira_em: datetime


@dataclass(frozen=True, slots=True)
class InfoConvite:
    nome: str
    email: str
    otpauth_uri: str
    expira_em: datetime


def _hash_convite(token: str) -> str:
    # 256 bits aleatórios: SHA-256 chega (como o refresh token).
    return hashlib.sha256(token.encode()).hexdigest()


def validar_papel_do_operador(papel: Papel, banco_id: uuid.UUID | None) -> None:
    if papel in PAPEIS_BANCO and banco_id is None:
        raise ErroNegocio("banco_obrigatorio", "Um operador de banco precisa do banco.")
    if papel in PAPEIS_KIXI and banco_id is not None:
        raise ErroNegocio("banco_proibido", "Um operador da Kixi não pertence a um banco.")
    if papel not in PAPEIS_BANCO | PAPEIS_KIXI:
        raise ErroNegocio("papel_invalido", "Papel de operador inválido.")


async def validar_operador_novo(
    session: AsyncSession, *, nome: str, email: str, papel: Papel, banco_id: uuid.UUID | None
) -> tuple[str, str]:
    """Nome e e-mail normalizados de um operador a criar; recusa o que não se pode criar."""
    nome = " ".join(nome.split())
    if not 2 <= len(nome) <= 200:
        raise ErroNegocio("nome_invalido", "Indique o nome (2 a 200 caracteres).")
    email = domain.normalizar_email(email)
    validar_papel_do_operador(papel, banco_id)
    if banco_id is not None and not await banco_ativo(session, banco_id):
        raise ErroNegocio("banco_invalido", "Banco desconhecido ou inativo.")
    if await session.scalar(select(Operador.id).where(Operador.email == email)) is not None:
        raise ErroNegocio("email_em_uso", "Já existe um operador com este e-mail.", status=409)
    return nome, email


async def _operador_para_alterar(session: AsyncSession, operador_id: uuid.UUID) -> Operador:
    operador = await session.scalar(
        select(Operador).where(Operador.id == operador_id).with_for_update()
    )
    if operador is None:
        raise ErroNegocio("nao_encontrado", "Operador não encontrado.", status=404)
    return operador


async def _novo_convite(session: AsyncSession, operador: Operador) -> ConviteGerado:
    """Anula o convite aberto, se houver, e cria outro."""
    p = parametros_autenticacao()
    agora = _agora()
    await session.execute(
        update(ConviteOperador)
        .where(
            ConviteOperador.operador_id == operador.id,
            ConviteOperador.usado_em.is_(None),
            ConviteOperador.anulado_em.is_(None),
        )
        .values(anulado_em=agora)
    )
    token = secrets.token_urlsafe(32)
    expira_em = agora + timedelta(seconds=p.convite_validade_segundos)
    session.add(
        ConviteOperador(
            operador_id=operador.id,
            token_hash=_hash_convite(token),
            expira_em=expira_em,
            tentativas_falhadas=0,
        )
    )
    cfg = get_settings()
    base = cfg.url_portal_banco if operador.banco_id else cfg.url_backoffice
    # No fragmento (#): o token não chega aos logs do servidor web; a app lê-o e chama a API.
    return ConviteGerado(operador.email, operador.nome, f"{base}/convite#token={token}", expira_em)


async def _credenciais_novas(operador: Operador) -> None:
    """Palavra-passe que ninguém conhece e segredo TOTP novo: até aceitar o convite, a conta
    não entra (e o login exige também `ativado_em`)."""
    operador.hash_palavra_passe = await hash_palavra_passe_async(secrets.token_urlsafe(32))
    operador.totp_segredo_cifrado = cifrar(
        pyotp.random_base32(), CAMPO_TOTP_OPERADOR, id_linha=operador.id
    )
    operador.ativado_em = None
    operador.tentativas_falhadas = 0
    operador.bloqueado_ate = None


async def _revogar_sessoes_do_operador(
    session: AsyncSession, redis: Redis, operador_id: uuid.UUID
) -> None:
    """Todas as sessões do operador terminam já (os tokens de acesso também, pelo Redis)."""
    familias = (
        await session.scalars(
            select(Sessao.familia_id)
            .where(Sessao.operador_id == operador_id, Sessao.revogada_em.is_(None))
            .distinct()
        )
    ).all()
    for familia in familias:
        await _revogar_familia(session, redis, familia)


async def criar_operador_convidado(
    session: AsyncSession,
    *,
    nome: str,
    email: str,
    papel: Papel,
    banco_id: uuid.UUID | None,
) -> tuple[uuid.UUID, ConviteGerado]:
    nome, email = await validar_operador_novo(
        session, nome=nome, email=email, papel=papel, banco_id=banco_id
    )
    operador = Operador(
        id=uuid7(),
        nome=nome,
        email=email,
        papel=papel.value,
        banco_id=banco_id,
        ativo=True,
    )
    await _credenciais_novas(operador)
    session.add(operador)
    await session.flush()
    return operador.id, await _novo_convite(session, operador)


async def desativar_operador(session: AsyncSession, redis: Redis, operador_id: uuid.UUID) -> None:
    operador = await _operador_para_alterar(session, operador_id)
    if not operador.ativo:
        raise ErroNegocio("ja_inativo", "O operador já está inativo.", status=409)
    operador.ativo = False
    await session.execute(
        update(ConviteOperador)
        .where(
            ConviteOperador.operador_id == operador.id,
            ConviteOperador.usado_em.is_(None),
            ConviteOperador.anulado_em.is_(None),
        )
        .values(anulado_em=_agora())
    )
    await _revogar_sessoes_do_operador(session, redis, operador.id)
    await session.flush()


async def reativar_operador(session: AsyncSession, operador_id: uuid.UUID) -> ConviteGerado:
    """Volta com credenciais novas e um convite: as antigas podem ter sido a razão da
    desativação (revisão de segurança M1)."""
    operador = await _operador_para_alterar(session, operador_id)
    if operador.ativo:
        raise ErroNegocio("ja_ativo", "O operador já está ativo.", status=409)
    operador.ativo = True
    await _credenciais_novas(operador)
    convite = await _novo_convite(session, operador)
    await session.flush()
    return convite


async def revogar_sessoes_do_banco(
    session: AsyncSession, redis: Redis, banco_id: uuid.UUID
) -> None:
    """Banco desativado: as sessões dos seus operadores terminam já (revisão M2). O login e
    a renovação também recusam operadores de bancos inativos."""
    ids = (await session.scalars(select(Operador.id).where(Operador.banco_id == banco_id))).all()
    for operador_id in ids:
        await _revogar_sessoes_do_operador(session, redis, operador_id)


async def mudar_papel_operador(
    session: AsyncSession, redis: Redis, operador_id: uuid.UUID, papel: Papel
) -> None:
    """O papel novo tem de ser do mesmo lado (Kixi ou banco). As sessões terminam: o papel
    vai no token."""
    operador = await _operador_para_alterar(session, operador_id)
    validar_papel_do_operador(papel, operador.banco_id)
    if operador.papel == papel.value:
        raise ErroNegocio("sem_alteracoes", "O operador já tem este papel.", status=409)
    operador.papel = papel.value
    await _revogar_sessoes_do_operador(session, redis, operador.id)
    await session.flush()


async def repor_acesso_operador(
    session: AsyncSession, redis: Redis, operador_id: uuid.UUID
) -> ConviteGerado:
    """Palavra-passe e TOTP perdidos (ou convite expirado): credenciais novas e um convite."""
    operador = await _operador_para_alterar(session, operador_id)
    if not operador.ativo:
        raise ErroNegocio("operador_inativo", "Reative o operador primeiro.", status=409)
    await _credenciais_novas(operador)
    await _revogar_sessoes_do_operador(session, redis, operador.id)
    convite = await _novo_convite(session, operador)
    await session.flush()
    return convite


async def enviar_convite(mensageiro: Mensageiro, convite: ConviteGerado) -> None:
    horas = (convite.expira_em - _agora()).total_seconds() // 3600
    await _enviar_sem_falhar(
        mensageiro,
        Mensagem(
            "email",
            convite.email,
            "Acesso à Kixi Capital",
            f"Olá {convite.nome},\n\nFoi criado (ou reposto) o seu acesso à Kixi Capital. Para "
            f"definir a palavra-passe e configurar a aplicação autenticadora, abra esta "
            f"ligação (válida {int(horas)} horas, só uma vez):\n{convite.ligacao}\n\n"
            "Se não esperava este e-mail, ignore-o e avise a Kixi Capital.",
        ),
    )


async def _convites_abertos(
    session: AsyncSession, operador_ids: set[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    if not operador_ids:
        return {}
    linhas = await session.execute(
        select(ConviteOperador.operador_id, ConviteOperador.expira_em).where(
            ConviteOperador.operador_id.in_(operador_ids),
            ConviteOperador.usado_em.is_(None),
            ConviteOperador.anulado_em.is_(None),
        )
    )
    return {operador_id: expira_em for operador_id, expira_em in linhas.all()}


def _resumo(o: Operador, convites: dict[uuid.UUID, datetime]) -> ResumoOperador:
    return ResumoOperador(
        id=o.id,
        nome=o.nome,
        email=o.email,
        papel=o.papel,
        banco_id=o.banco_id,
        ativo=o.ativo,
        ativado_em=o.ativado_em,
        bloqueado_ate=o.bloqueado_ate,
        convite_expira_em=convites.get(o.id),
    )


async def listar_operadores(session: AsyncSession) -> list[ResumoOperador]:
    operadores = list(
        (await session.scalars(select(Operador).order_by(Operador.nome, Operador.id))).all()
    )
    convites = await _convites_abertos(session, {o.id for o in operadores})
    return [_resumo(o, convites) for o in operadores]


async def resumo_operador(session: AsyncSession, operador_id: uuid.UUID) -> ResumoOperador | None:
    o = await session.get(Operador, operador_id)
    if o is None:
        return None
    return _resumo(o, await _convites_abertos(session, {o.id}))


def _convite_invalido() -> ErroNegocio:
    return ErroNegocio("ligacao_invalida", "Ligação inválida ou expirada.", status=400)


async def _convite_valido(session: AsyncSession, token: str) -> tuple[ConviteOperador, Operador]:
    if not 20 <= len(token) <= 100:
        raise _convite_invalido()
    convite = await session.scalar(
        select(ConviteOperador)
        .where(ConviteOperador.token_hash == _hash_convite(token))
        .with_for_update()
    )
    if (
        convite is None
        or convite.usado_em is not None
        or convite.anulado_em is not None
        or convite.expira_em <= _agora()
    ):
        raise _convite_invalido()
    operador = await session.get(Operador, convite.operador_id, with_for_update=True)
    if operador is None or not operador.ativo:
        raise _convite_invalido()
    return convite, operador


async def abrir_convite(session: AsyncSession, token: str) -> InfoConvite:
    """O nome, o e-mail e o URI otpauth (QR) para a app autenticadora. Não gasta o convite:
    só quem tem a ligação (enviada para o e-mail do operador) chega aqui. Cada abertura gera
    um segredo TOTP novo: uma cópia vista antes deixa de servir (revisão B1)."""
    convite, operador = await _convite_valido(session, token)
    segredo = pyotp.random_base32()
    async with com_acao(session, "abrir_convite"):
        operador.totp_segredo_cifrado = cifrar(segredo, CAMPO_TOTP_OPERADOR, id_linha=operador.id)
    await session.commit()
    return InfoConvite(
        nome=operador.nome,
        email=operador.email,
        otpauth_uri=pyotp.TOTP(segredo).provisioning_uri(
            name=operador.email, issuer_name="Kixi Capital"
        ),
        expira_em=convite.expira_em,
    )


async def aceitar_convite(
    session: AsyncSession, redis: Redis, token: str, palavra_passe: str, codigo_totp: str
) -> None:
    """Define a palavra-passe e confirma a app autenticadora com um código certo. À N.ª
    tentativa errada o convite é anulado (é preciso pedir outro, com quatro olhos)."""
    p = parametros_autenticacao()
    convite, operador = await _convite_valido(session, token)
    domain.validar_palavra_passe(
        palavra_passe, p.palavra_passe_min, p.palavra_passe_max, operador.email
    )
    segredo = decifrar(operador.totp_segredo_cifrado, CAMPO_TOTP_OPERADOR, id_linha=operador.id)
    passo = _passo_totp(segredo, codigo_totp)
    if passo is None or not await _passo_totp_novo(redis, operador.id, passo):
        async with com_acao(session, "convite_codigo_errado"):
            convite.tentativas_falhadas += 1
            if convite.tentativas_falhadas >= p.convite_max_tentativas:
                convite.anulado_em = _agora()
        await session.commit()
        raise ErroNegocio("codigo_invalido", "Código de autenticação inválido.", status=400)
    definir_ator(f"{operador.papel}:{operador.id}")
    await sincronizar_contexto(session)
    async with com_acao(session, "aceitar_convite"):
        convite.usado_em = _agora()
        operador.hash_palavra_passe = await hash_palavra_passe_async(palavra_passe)
        operador.ativado_em = _agora()
        operador.tentativas_falhadas = 0
        operador.bloqueado_ate = None
    await session.commit()


# --- RF-AUT-04: recuperação da palavra-passe por OTP -------------------------------------


async def pedir_recuperacao(
    session: AsyncSession, redis: Redis, mensageiro: Mensageiro, identificador: str
) -> uuid.UUID:
    """Envia um código por SMS. A resposta é igual quer a conta exista quer não (devolve
    sempre um desafio_id), para não revelar quem tem conta."""
    p = parametros_autenticacao()
    utilizador = await _procurar_utilizador(session, identificador)
    await session.commit()
    if utilizador is None or utilizador.estado == "suspenso":
        return uuid.UUID(await otp.emitir_falso(redis, OTP_RECUPERAR, p))
    try:
        emitido = await otp.emitir(redis, OTP_RECUPERAR, str(utilizador.id), p)
    except ErroNegocio:
        # Quota esgotada: não se diz (seria um sinal de que a conta existe), não se envia.
        return uuid.UUID(await otp.emitir_falso(redis, OTP_RECUPERAR, p))
    await _enviar_sem_falhar(mensageiro, _sms_codigo(utilizador.telefone, emitido.codigo, p))
    return uuid.UUID(emitido.desafio_id)


async def concluir_recuperacao(
    session: AsyncSession,
    redis: Redis,
    mensageiro: Mensageiro,
    desafio_id: uuid.UUID,
    codigo: str,
    nova_palavra_passe: str,
) -> None:
    """Define a nova palavra-passe, desbloqueia a conta e termina todas as sessões."""
    p = parametros_autenticacao()
    sujeito = await otp.sujeito_do_desafio(redis, str(desafio_id), OTP_RECUPERAR)
    if sujeito is None:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    utilizador = await session.get(Utilizador, uuid.UUID(sujeito), with_for_update=True)
    if utilizador is None:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    await _verificar_bloqueio(redis, utilizador)
    # Política primeiro: uma palavra-passe fraca não gasta o código.
    domain.validar_palavra_passe(
        nova_palavra_passe,
        p.palavra_passe_min,
        p.palavra_passe_max,
        utilizador.email,
        utilizador.telefone,
    )
    try:
        await otp.verificar(redis, str(desafio_id), OTP_RECUPERAR, codigo, p)
    except ErroNegocio:
        # Os códigos errados da recuperação também contam para o bloqueio (A2).
        if bloqueio := await _registar_falha(session, redis, utilizador, p):
            raise bloqueio from None
        raise

    definir_ator(f"{Papel.PARTICIPANTE.value}:{utilizador.id}")
    await sincronizar_contexto(session)
    novo_hash = await hash_palavra_passe_async(nova_palavra_passe)
    familias = (
        await session.scalars(
            select(Sessao.familia_id)
            .where(Sessao.utilizador_id == utilizador.id, Sessao.revogada_em.is_(None))
            .distinct()
        )
    ).all()
    await _limpar_falhas(redis, utilizador)
    async with com_acao(session, "recuperar_palavra_passe"):
        utilizador.hash_palavra_passe = novo_hash
        utilizador.tentativas_falhadas = 0
        utilizador.bloqueado_ate = None
        for familia in familias:
            await _revogar_familia(session, redis, familia)
    await session.commit()
    await _enviar_sem_falhar(
        mensageiro,
        Mensagem(
            "email",
            utilizador.email,
            "A sua palavra-passe foi alterada",
            "A palavra-passe da sua conta Kixi Capital foi alterada e as sessões abertas "
            "foram terminadas. Se não foi você, contacte-nos de imediato.",
        ),
    )


# --- Dados do participante para o banco (B03, B04) e para o próprio (16) ---------------------


def mascarar_bi(bi: str) -> str:
    """004718263LA032 -> 00••••••LA032 (mockup B03)."""
    return f"{bi[:2]}••••••{bi[-5:]}" if len(bi) > 7 else "••••"


def mascarar_conta(numero: str) -> str:
    """0040000012345678901 -> 0040 •••• 8901 (mockups B03 e 16)."""
    return f"{numero[:4]} •••• {numero[-4:]}" if len(numero) > 8 else "••••"


@dataclass(frozen=True, slots=True)
class ResumoParticipante:
    nome_completo: str
    bi_mascarado: str
    conta_mascarada: str


@dataclass(frozen=True, slots=True)
class DadosParticipante:
    """O mínimo para o banco confirmar a titularidade (B04, Lei 22/11): sem e-mail nem
    telefone. Quem chama regista a consulta na auditoria."""

    nome_completo: str
    data_nascimento: date
    bilhete_identidade: str
    nif: str
    numero_conta: str


async def resumos_participantes(
    session: AsyncSession, pares: list[tuple[uuid.UUID, uuid.UUID]]
) -> dict[uuid.UUID, ResumoParticipante]:
    """Para a fila do banco: (utilizador_id, conta_bancaria_id) -> nome e dados mascarados."""
    if not pares:
        return {}
    utilizadores = {
        u.id: u
        for u in await session.scalars(
            select(Utilizador).where(Utilizador.id.in_({u for u, _ in pares}))
        )
    }
    contas = {
        c.id: c
        for c in await session.scalars(
            select(ContaBancaria).where(ContaBancaria.id.in_({c for _, c in pares}))
        )
    }
    resumos = {}
    for utilizador_id, conta_id in pares:
        u, c = utilizadores.get(utilizador_id), contas.get(conta_id)
        if u is None or c is None:
            continue
        resumos[utilizador_id] = ResumoParticipante(
            nome_completo=u.nome_completo,
            bi_mascarado=mascarar_bi(decifrar(u.bi_cifrado, CAMPO_BI, id_linha=u.id)),
            conta_mascarada=mascarar_conta(_numero(c)),
        )
    return resumos


def _numero(conta: ContaBancaria) -> str:
    return decifrar(conta.numero_cifrado, CAMPO_CONTA, id_linha=conta.id)


async def dados_completos(
    session: AsyncSession,
    utilizador_id: uuid.UUID,
    conta_bancaria_id: uuid.UUID,
    banco_id: uuid.UUID,
) -> DadosParticipante:
    u = await session.get(Utilizador, utilizador_id)
    c = await session.get(ContaBancaria, conta_bancaria_id)
    # A conta tem de ser do banco que pede (defesa em profundidade, TC-17).
    if u is None or c is None or c.utilizador_id != u.id or c.banco_id != banco_id:
        raise ErroNegocio("nao_encontrado", "Participante não encontrado.", status=404)
    return DadosParticipante(
        nome_completo=u.nome_completo,
        data_nascimento=u.data_nascimento,
        bilhete_identidade=decifrar(u.bi_cifrado, CAMPO_BI, id_linha=u.id),
        nif=decifrar(u.nif_cifrado, CAMPO_NIF, id_linha=u.id),
        numero_conta=_numero(c),
    )


async def nomes_dos_participantes(
    session: AsyncSession, utilizador_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Só o nome (B05, O04): sem BI, conta nem contactos (RNF-13)."""
    if not utilizador_ids:
        return {}
    linhas = await session.execute(
        select(Utilizador.id, Utilizador.nome_completo).where(Utilizador.id.in_(utilizador_ids))
    )
    return {u: nome for u, nome in linhas.all()}


async def telefone_de(session: AsyncSession, utilizador_id: uuid.UUID) -> str | None:
    return await session.scalar(select(Utilizador.telefone).where(Utilizador.id == utilizador_id))


async def utilizador(session: AsyncSession, utilizador_id: uuid.UUID) -> Utilizador | None:
    return await session.get(Utilizador, utilizador_id)


async def conta_principal_mascarada(session: AsyncSession, utilizador_id: uuid.UUID) -> str | None:
    conta = await session.scalar(
        select(ContaBancaria).where(
            ContaBancaria.utilizador_id == utilizador_id, ContaBancaria.principal.is_(True)
        )
    )
    return mascarar_conta(_numero(conta)) if conta else None


# --- Contas para as instruções da CLKC (RF-LIQ-01, 03) ----------------------------------------


async def conta_principal(session: AsyncSession, utilizador_id: uuid.UUID) -> uuid.UUID | None:
    """A conta principal do participante (a que aparece no texto do mandato, ecrã 14)."""
    return await session.scalar(
        select(ContaBancaria.id).where(
            ContaBancaria.utilizador_id == utilizador_id, ContaBancaria.principal.is_(True)
        )
    )


async def conta_do_participante(
    session: AsyncSession, utilizador_id: uuid.UUID, banco_id: uuid.UUID
) -> uuid.UUID | None:
    """A conta do participante no banco que o validou (a do mandato): a principal, se houver
    mais do que uma nesse banco."""
    return await session.scalar(
        select(ContaBancaria.id)
        .where(ContaBancaria.utilizador_id == utilizador_id, ContaBancaria.banco_id == banco_id)
        .order_by(ContaBancaria.principal.desc(), ContaBancaria.criado_em)
        .limit(1)
    )


async def numeros_de_conta(
    session: AsyncSession, conta_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Os números em claro, **só** para o envelope cifrado do lote (regra 7): nunca para
    logs, respostas da API nem auditoria."""
    if not conta_ids:
        return {}
    contas = await session.scalars(select(ContaBancaria).where(ContaBancaria.id.in_(conta_ids)))
    return {c.id: _numero(c) for c in contas}


async def contas_mascaradas(
    session: AsyncSession, conta_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """0040 •••• 8901 (detalhe do lote no backoffice, O05)."""
    return {i: mascarar_conta(n) for i, n in (await numeros_de_conta(session, conta_ids)).items()}


# --- Destinos das notificações (RF-NOT): só para o worker que envia, nunca para logs --------


@dataclass(frozen=True, slots=True)
class Contactos:
    telefone: str | None  # só verificado
    email: str | None  # só verificado (um e-mail por confirmar pode ser de outra pessoa)


async def contactos_de(session: AsyncSession, utilizador_id: uuid.UUID) -> Contactos | None:
    """O telefone e o e-mail verificados de um participante ativo, para o envio de uma
    notificação. Um participante suspenso ou pendente não recebe avisos."""
    u = await session.get(Utilizador, utilizador_id)
    if u is None or u.estado != "ativo":
        return None
    return Contactos(
        telefone=u.telefone if u.telefone_verificado_em is not None else None,
        email=u.email if u.email_verificado_em is not None else None,
    )


async def operadores_a_avisar(
    session: AsyncSession, papel: Papel | str, banco_id: uuid.UUID | None = None
) -> list[uuid.UUID]:
    """Os operadores ativos com `papel` (e desse banco, se `banco_id`). Um papel de banco
    sem banco não devolve ninguém (TC-17: um aviso de um banco não chega a outro)."""
    papel = Papel(papel)
    consulta = select(Operador.id).where(Operador.papel == papel.value, Operador.ativo.is_(True))
    if papel in _PAPEIS_BANCO:
        if banco_id is None:
            return []
        consulta = consulta.where(Operador.banco_id == banco_id)
    return list((await session.scalars(consulta.order_by(Operador.id))).all())


@dataclass(frozen=True, slots=True)
class DescricaoOperador:
    nome: str
    papel: str
    banco_id: uuid.UUID | None
    ativo: bool


async def operadores_por_ids(
    session: AsyncSession, operador_ids: set[uuid.UUID]
) -> dict[uuid.UUID, DescricaoOperador]:
    """Nome, papel e banco dos operadores (também os inativos), para mostrar quem fez cada
    ação na auditoria (O09). Só leitura; sem e-mail."""
    if not operador_ids:
        return {}
    linhas = await session.execute(
        select(Operador.id, Operador.nome, Operador.papel, Operador.banco_id, Operador.ativo).where(
            Operador.id.in_(operador_ids)
        )
    )
    return {
        ident: DescricaoOperador(nome, papel, banco_id, ativo)
        for ident, nome, papel, banco_id, ativo in linhas.all()
    }


async def email_de_operador(
    session: AsyncSession, operador_id: uuid.UUID
) -> tuple[str, uuid.UUID | None] | None:
    """(e-mail, banco) de um operador ativo, para os avisos da CLKC. O banco escolhe a
    ligação (portal do banco ou backoffice)."""
    linha = (
        await session.execute(
            select(Operador.email, Operador.banco_id).where(
                Operador.id == operador_id, Operador.ativo.is_(True)
            )
        )
    ).first()
    return (linha[0], linha[1]) if linha else None


async def ativos_entre(session: AsyncSession, utilizador_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Dos `utilizador_ids`, os participantes ativos (avisos opt-in; revisão S5)."""
    if not utilizador_ids:
        return set()
    return set(
        (
            await session.scalars(
                select(Utilizador.id).where(
                    Utilizador.id.in_(utilizador_ids), Utilizador.estado == "ativo"
                )
            )
        ).all()
    )


# --- RF-BKO-05: contagens agregadas para os relatórios (sem dados pessoais) -----------------


async def contagens_participantes(
    session: AsyncSession, banco_id: uuid.UUID | None = None
) -> list[tuple[str, uuid.UUID, int]]:
    """(estado da conta, banco da conta principal, n.º de participantes). Só contagens
    (RNF-13); com `banco_id`, só os desse banco."""
    consulta = (
        select(Utilizador.estado, ContaBancaria.banco_id, func.count(func.distinct(Utilizador.id)))
        .join(
            ContaBancaria,
            (ContaBancaria.utilizador_id == Utilizador.id) & ContaBancaria.principal.is_(True),
        )
        .group_by(Utilizador.estado, ContaBancaria.banco_id)
        .order_by(ContaBancaria.banco_id, Utilizador.estado)
    )
    if banco_id is not None:
        consulta = consulta.where(ContaBancaria.banco_id == banco_id)
    return [(estado, banco, int(n)) for estado, banco, n in (await session.execute(consulta)).all()]
