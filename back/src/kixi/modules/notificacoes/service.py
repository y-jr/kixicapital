"""Interface pública do módulo notificacoes.

Modelos e envio por SMS, e-mail e push (RF-NOT).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Neste passo (S0) só existe o envio direto de códigos e ligações de autenticação. Os
códigos nunca vão para logs nem para a BD em claro (RNF-13): o SMS em dev é entregue no
Mailpit, onde quem desenvolve o vê sem que fique registado em lado nenhum.
"""

import asyncio
import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from kixi.config import get_settings

_log = logging.getLogger("kixi.notificacoes")

__all__ = ["Mensageiro", "MensageiroMemoria", "MensageiroSmtp", "Mensagem", "get_mensageiro"]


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
    """Para testes: guarda as mensagens em vez de as enviar."""

    enviadas: list[Mensagem] = field(default_factory=list)

    async def enviar(self, mensagem: Mensagem) -> None:
        self.enviadas.append(mensagem)


class MensageiroSmtp:
    """E-mail por SMTP. Com `sms_driver = "mailpit"` (só dev), os SMS também vão por aqui,
    para o endereço fictício `<telefone>@sms.kixi.local`."""

    async def enviar(self, mensagem: Mensagem) -> None:
        settings = get_settings()
        if mensagem.canal == "sms":
            if settings.sms_driver != "mailpit" or settings.ambiente != "dev":
                # Fornecedor de SMS por definir (questão a levar à equipa Kixi).
                raise RuntimeError("sem fornecedor de SMS configurado")
            destino = f"{mensagem.destino.lstrip('+')}@sms.kixi.local"
        else:
            destino = mensagem.destino

        email = EmailMessage()
        email["From"] = settings.email_remetente
        email["To"] = destino
        email["Subject"] = mensagem.assunto
        email.set_content(mensagem.texto)
        try:
            await asyncio.to_thread(self._enviar, email)
        except OSError:
            # Corre depois da resposta: regista-se a falha (sem destino nem conteúdo) e o
            # participante pede outro código. TODO(RF-NOT): fila com novas tentativas.
            _log.warning("falha ao enviar mensagem", extra={"canal": mensagem.canal})

    @staticmethod
    def _enviar(email: EmailMessage) -> None:
        settings = get_settings()
        with smtplib.SMTP(settings.smtp_host, settings.smtp_porta, timeout=10) as smtp:
            smtp.send_message(email)


_smtp = MensageiroSmtp()


async def get_mensageiro() -> Mensageiro:
    return _smtp
