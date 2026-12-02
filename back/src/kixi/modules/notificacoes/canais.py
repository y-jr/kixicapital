"""Drivers dos canais (RF-NOT-01, 02). Usados pelo serviço; os outros módulos importam-nos
pelo `notificacoes.service`.

- SMS e e-mail: `Mensageiro`. Em dev, `MensageiroSmtp` entrega os SMS no Mailpit
  (`sms_driver = "mailpit"`); o fornecedor real de SMS está por definir (a confirmar).
- Push: `EmissorPush`. Com `KIXI_PUSH_DRIVER=fcm` e uma conta de serviço (`KIXI_FCM_*`),
  `PushFcm` (FCM HTTP v1). Sem isso, `PushNenhum`: o envio falha com `CanalIndisponivel` e a
  notificação fica `falhou`, sem novas tentativas. Projeto Firebase e parecer do DPO: a
  confirmar.

Nenhum driver regista destinos nem conteúdos (RNF-13).
"""

import asyncio
import json
import logging
import re
import smtplib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import httpx
import jwt

from kixi.config import Settings, get_settings

_log = logging.getLogger("kixi.notificacoes")


_QUEBRAS = re.compile(r"[\x00-\x1f\x7f]+")


def assunto_seguro(assunto: str) -> str:
    """Sem caracteres de controlo (CR/LF) e com tamanho limitado."""
    return _QUEBRAS.sub(" ", assunto).strip()[:200]


class CanalIndisponivel(RuntimeError):
    """O canal não está configurado neste ambiente: não vale a pena tentar outra vez."""


@dataclass(frozen=True, slots=True)
class Mensagem:
    canal: str  # sms | email
    destino: str
    assunto: str
    texto: str


class Mensageiro(Protocol):
    async def enviar(self, mensagem: Mensagem) -> None: ...


@dataclass
class MensageiroMemoria:
    """Para testes: guarda as mensagens em vez de as enviar. Com `falhar`, lança OSError
    (para testar as novas tentativas do outbox)."""

    enviadas: list[Mensagem] = field(default_factory=list)
    falhar: bool = False

    async def enviar(self, mensagem: Mensagem) -> None:
        if self.falhar:
            raise OSError("falha simulada")
        self.enviadas.append(mensagem)

    async def entregar(self, mensagem: Mensagem) -> None:
        await self.enviar(mensagem)


class MensageiroSmtp:
    """E-mail por SMTP. Com `sms_driver = "mailpit"` (só dev), os SMS também vão por aqui,
    para o endereço fictício `<telefone>@sms.kixi.local`."""

    async def enviar(self, mensagem: Mensagem) -> None:
        """Envio direto (códigos e ligações da identidade): uma falha só fica no log, e o
        participante pede outro código."""
        try:
            await self.entregar(mensagem)
        except OSError:
            _log.warning("falha ao enviar mensagem", extra={"canal": mensagem.canal})

    async def entregar(self, mensagem: Mensagem) -> None:
        """Envio do outbox: uma falha propaga-se, para o worker voltar a tentar."""
        settings = get_settings()
        if mensagem.canal == "sms":
            if settings.sms_driver != "mailpit" or settings.ambiente != "dev":
                # Fornecedor de SMS por definir (questão a levar à equipa Kixi).
                raise CanalIndisponivel("sem fornecedor de SMS configurado")
            destino = f"{mensagem.destino.lstrip('+')}@sms.kixi.local"
        else:
            destino = mensagem.destino

        email = EmailMessage()
        email["From"] = settings.email_remetente
        email["To"] = destino
        # B6 (revisão S5): nenhum CR/LF chega a um cabeçalho (injeção de cabeçalhos).
        email["Subject"] = assunto_seguro(mensagem.assunto)
        email.set_content(mensagem.texto)
        await asyncio.to_thread(self._enviar, email)

    @staticmethod
    def _enviar(email: EmailMessage) -> None:
        settings = get_settings()
        with smtplib.SMTP(settings.smtp_host, settings.smtp_porta, timeout=10) as smtp:
            smtp.send_message(email)


@dataclass(frozen=True, slots=True)
class MensagemPush:
    token: str
    titulo: str  # sem valores nem contas (RF-NOT-02, Lei 22/11)
    corpo: str
    dados: dict[str, str]  # só ids (para a app abrir o ecrã certo)


class EmissorPush(Protocol):
    async def enviar(self, mensagem: MensagemPush) -> None: ...


class PushNenhum:
    """Sem FCM configurado (por omissão; credenciais a confirmar)."""

    async def enviar(self, mensagem: MensagemPush) -> None:
        raise CanalIndisponivel("push sem fornecedor configurado")


class TokenPushInvalido(Exception):
    """O FCM diz que o token já não existe (`UNREGISTERED`: app desinstalada ou token
    renovado). O dispositivo apaga-se; não se volta a tentar para ele."""


class ErroFcm(Exception):
    """Falha transitória do FCM ou da rede (5xx, 429, ...): o outbox volta a tentar."""

    def __init__(self, estado: int) -> None:
        super().__init__(f"fcm_{estado}")
        self.estado = estado


FCM_OAUTH_URL = "https://oauth2.googleapis.com/token"
FCM_ESCOPO = "https://www.googleapis.com/auth/firebase.messaging"
FCM_URL = "https://fcm.googleapis.com/v1/projects/{projeto}/messages:send"
_PROJETO_FIREBASE = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")


@dataclass(frozen=True, slots=True)
class ContaServicoFcm:
    """A conta de serviço do Firebase (chave JSON). A chave privada nunca sai em `repr`."""

    projeto_id: str
    email: str
    chave_privada: str = field(repr=False)
    chave_id: str | None = None

    @classmethod
    def de_json(cls, texto: str, projeto_id: str = "") -> "ContaServicoFcm":
        """Lê a chave JSON. Recusa um `token_uri` que não seja o da Google (a assinatura
        nunca vai para outro sítio) e um id de projeto inválido."""
        dados = json.loads(texto)
        if not isinstance(dados, dict) or dados.get("type") != "service_account":
            raise ValueError("a chave do FCM não é de uma conta de serviço")
        if dados.get("token_uri", FCM_OAUTH_URL) != FCM_OAUTH_URL:
            raise ValueError("token_uri inesperado na chave do FCM")
        projeto = projeto_id or str(dados.get("project_id", ""))
        if not _PROJETO_FIREBASE.fullmatch(projeto):
            raise ValueError("id do projeto Firebase inválido")
        email, chave = dados.get("client_email"), dados.get("private_key")
        if not (isinstance(email, str) and isinstance(chave, str) and email and chave):
            raise ValueError("a chave do FCM não tem client_email ou private_key")
        chave_id = dados.get("private_key_id")
        return cls(projeto, email, chave, chave_id if isinstance(chave_id, str) else None)


def _codigos_erro_fcm(resposta: httpx.Response) -> set[str]:
    """Os `errorCode` do FCM (em `error.details[]`) e o `error.status`."""
    try:
        erro = resposta.json().get("error", {})
    except ValueError:
        return set()
    if not isinstance(erro, dict):
        return set()
    codigos = {str(erro.get("status", ""))}
    for detalhe in erro.get("details") or []:
        if isinstance(detalhe, dict) and detalhe.get("errorCode"):
            codigos.add(str(detalhe["errorCode"]))
    return codigos - {""}


class PushFcm:
    """FCM HTTP v1 (RF-NOT-02) com uma conta de serviço: OAuth2 com um JWT assinado (RS256)
    trocado por um token de acesso de 1 h, guardado em memória até 1 min antes de acabar.

    Sem dependências novas (PyJWT + cryptography + httpx). Nunca regista o token do
    dispositivo nem o texto (RNF-13). Erros:

    - `UNREGISTERED` → `TokenPushInvalido` (o dispositivo apaga-se). Um 404 sem esse código
      (ex.: projeto errado) não apaga nada: seria apagar todos os telemóveis por engano;
    - credenciais recusadas (400/401/403 no token, 403 no envio) → `CanalIndisponivel`;
    - 401 no envio → renova o token de acesso uma vez;
    - o resto (429, 5xx, rede) → `ErroFcm` ou o erro do httpx: o outbox volta a tentar.
    """

    def __init__(
        self,
        conta: ContaServicoFcm,
        transporte: httpx.AsyncBaseTransport | None = None,
        relogio: Callable[[], float] = time.time,
    ) -> None:
        self._conta = conta
        self._transporte = transporte
        self._relogio = relogio
        self._token: tuple[str, float] | None = None  # (token, expira em)

    def _assercao(self) -> str:
        agora = int(self._relogio())
        return jwt.encode(
            {
                "iss": self._conta.email,
                "scope": FCM_ESCOPO,
                "aud": FCM_OAUTH_URL,
                "iat": agora,
                "exp": agora + 3600,
            },
            self._conta.chave_privada,
            algorithm="RS256",
            headers={"kid": self._conta.chave_id} if self._conta.chave_id else None,
        )

    async def _token_acesso(self, cliente: httpx.AsyncClient) -> str:
        if self._token is not None and self._token[1] - 60 > self._relogio():
            return self._token[0]
        r = await cliente.post(
            FCM_OAUTH_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": self._assercao(),
            },
        )
        if r.status_code in (400, 401, 403):
            _log.error("fcm_credenciais_recusadas", extra={"estado": r.status_code})
            raise CanalIndisponivel("credenciais do FCM recusadas")
        if r.status_code != 200:
            raise ErroFcm(r.status_code)
        dados = r.json()
        token = dados.get("access_token")
        if not isinstance(token, str) or not token:
            raise ErroFcm(r.status_code)
        self._token = (token, self._relogio() + int(dados.get("expires_in", 3600)))
        return token

    def _corpo(self, mensagem: MensagemPush) -> dict[str, Any]:
        return {
            "message": {
                "token": mensagem.token,
                "notification": {"title": mensagem.titulo, "body": mensagem.corpo},
                "data": dict(mensagem.dados),
            }
        }

    async def enviar(self, mensagem: MensagemPush) -> None:
        url = FCM_URL.format(projeto=self._conta.projeto_id)
        async with httpx.AsyncClient(transport=self._transporte, timeout=10) as cliente:
            for tentativa in (1, 2):
                token = await self._token_acesso(cliente)
                r = await cliente.post(
                    url, json=self._corpo(mensagem), headers={"Authorization": f"Bearer {token}"}
                )
                if r.status_code == 401 and tentativa == 1:
                    self._token = None  # revogado ou caducado antes do previsto
                    continue
                break
        if r.status_code == 200:
            return
        codigos = _codigos_erro_fcm(r)
        if "UNREGISTERED" in codigos:
            raise TokenPushInvalido("token de push sem registo")
        if r.status_code == 403:
            _log.error("fcm_sem_permissao", extra={"estado": r.status_code})
            raise CanalIndisponivel("FCM sem permissão para o projeto")
        _log.warning("fcm_falhou", extra={"estado": r.status_code})
        raise ErroFcm(r.status_code)


@dataclass
class PushMemoria:
    """Para testes."""

    enviadas: list[MensagemPush] = field(default_factory=list)

    async def enviar(self, mensagem: MensagemPush) -> None:
        self.enviadas.append(mensagem)


_smtp = MensageiroSmtp()


async def get_mensageiro() -> Mensageiro:
    return _smtp


def conta_servico_fcm(settings: Settings) -> ContaServicoFcm:
    """A conta de serviço de `KIXI_FCM_CONTA_SERVICO` (JSON) ou do ficheiro de
    `KIXI_FCM_CONTA_SERVICO_FICHEIRO`. Lança ValueError ou OSError se faltar ou for inválida."""
    if settings.fcm_conta_servico is not None:
        texto = settings.fcm_conta_servico.get_secret_value()
    elif settings.fcm_conta_servico_ficheiro:
        texto = Path(settings.fcm_conta_servico_ficheiro).read_text(encoding="utf-8")
    else:
        raise ValueError("sem conta de serviço do FCM")
    return ContaServicoFcm.de_json(texto, settings.fcm_projeto_id)


@lru_cache
def _push_fcm() -> EmissorPush:
    """Um só emissor por processo (guarda o token de acesso entre execuções)."""
    try:
        conta = conta_servico_fcm(get_settings())
    except (OSError, ValueError) as exc:
        # Sem credenciais válidas: comportamento de `nenhum` (sem mostrar o conteúdo).
        _log.error("fcm_sem_credenciais", extra={"erro": type(exc).__name__})
        return PushNenhum()
    return PushFcm(conta)


def emissor_push() -> EmissorPush:
    """O driver de `KIXI_PUSH_DRIVER`: `fcm` (com `KIXI_FCM_*`) ou `nenhum`."""
    if get_settings().push_driver == "fcm":
        return _push_fcm()
    return PushNenhum()
