"""Drivers dos canais (RF-NOT-01, 02). Usados pelo serviço; os outros módulos importam-nos
pelo `notificacoes.service`.

- SMS e e-mail: `Mensageiro`. Em dev, `MensageiroSmtp` entrega os SMS no Mailpit
  (`sms_driver = "mailpit"`); o fornecedor real de SMS está por definir (a confirmar).
- Push: `EmissorPush`. Por omissão `PushNenhum` (sem credenciais do FCM; a confirmar): o
  envio falha com `CanalIndisponivel` e a notificação fica `falhou`, sem novas tentativas.

Nenhum driver regista destinos nem conteúdos (RNF-13).
"""

import asyncio
import logging
import re
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from kixi.config import get_settings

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


@dataclass
class PushMemoria:
    """Para testes."""

    enviadas: list[MensagemPush] = field(default_factory=list)

    async def enviar(self, mensagem: MensagemPush) -> None:
        self.enviadas.append(mensagem)


_smtp = MensageiroSmtp()


async def get_mensageiro() -> Mensageiro:
    return _smtp


def emissor_push() -> EmissorPush:
    """O driver de `KIXI_PUSH_DRIVER`. Só existe `nenhum`; o FCM entra quando houver as
    credenciais (a confirmar)."""
    return PushNenhum()
