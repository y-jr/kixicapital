"""Contratos da API de conta e autenticação (secção 11, RF-AUT).

Os segredos (palavra-passe, códigos, tokens) vão sempre no corpo do pedido, nunca na query
string, que fica nos logs dos proxies. A validação fina (telefone, BI, idade, política da
palavra-passe) é feita no domínio, com mensagens próprias; aqui só os limites de tamanho.
"""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, PrivateAttr, SecretStr


class RegistoPedido(BaseModel):
    nome_completo: str = Field(min_length=3, max_length=200)
    data_nascimento: date
    bilhete_identidade: str = Field(min_length=14, max_length=20)  # 004718263LA041
    nif: str = Field(min_length=9, max_length=14)  # formato a confirmar
    telefone: str = Field(min_length=9, max_length=20)
    email: EmailStr
    banco_id: UUID
    numero_conta: str = Field(min_length=6, max_length=34)  # formato a confirmar
    palavra_passe: SecretStr = Field(max_length=256)
    # RF-AUT-06: os três consentimentos do mockup 05 são obrigatórios.
    aceita_termos_versao: str = Field(min_length=1, max_length=20)
    aceita_partilha_com_banco: bool
    aceita_debito_autorizado: bool


class RegistoResposta(BaseModel):
    utilizador_id: UUID
    desafio_id: UUID  # OTP enviado por SMS para verificar o telefone (RF-AUT-02)
    reenviar_em_segundos: int


class OtpVerificar(BaseModel):
    desafio_id: UUID
    codigo: str = Field(pattern=r"^\d{6}$")


class OtpReenviar(BaseModel):
    desafio_id: UUID


class ReenvioResposta(BaseModel):
    reenviar_em_segundos: int


class EmailVerificar(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class LoginPedido(BaseModel):
    identificador: str = Field(min_length=3, max_length=254)  # e-mail ou telefone
    palavra_passe: SecretStr = Field(max_length=256)


class DesafioDoisFatores(BaseModel):
    desafio_id: UUID
    metodo: str  # sms (participantes); totp é o dos operadores
    reenviar_em_segundos: int


class DoisFatoresPedido(BaseModel):
    desafio_id: UUID
    codigo: str = Field(pattern=r"^\d{6}$")


class LoginOperadorPedido(BaseModel):
    """Mockup B01: e-mail institucional, palavra-passe e código TOTP no mesmo passo."""

    email: EmailStr
    palavra_passe: SecretStr = Field(max_length=256)
    codigo_totp: str = Field(pattern=r"^\d{6}$")


class Tokens(BaseModel):
    access_token: str
    # Na app web (`X-Kixi-Cliente: web`) vem a null: o refresh token vai só no cookie
    # `kixi_refresh` (HttpOnly), fora do alcance do JavaScript (ASVS V3).
    refresh_token: str | None = None
    token_type: str = "bearer"
    expira_em_segundos: int
    # Fim absoluto da sessão (não se renova nas rotações): dá o Max-Age do cookie da web.
    _sessao_expira_em: datetime | None = PrivateAttr(default=None)

    @classmethod
    def emitir(
        cls,
        *,
        access_token: str,
        refresh_token: str,
        expira_em_segundos: int,
        sessao_expira_em: datetime,
    ) -> "Tokens":
        tokens = cls(
            access_token=access_token,
            refresh_token=refresh_token,
            expira_em_segundos=expira_em_segundos,
        )
        tokens._sessao_expira_em = sessao_expira_em
        return tokens

    @property
    def sessao_expira_em(self) -> datetime | None:
        return self._sessao_expira_em


class RefreshPedido(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class RefreshPedidoOpcional(BaseModel):
    """`/auth/refresh` e `/auth/sair`: o corpo é obrigatório na app móvel; na web
    (`X-Kixi-Cliente: web`) o token vem do cookie e o corpo é ignorado."""

    refresh_token: str | None = Field(default=None, min_length=20, max_length=200)


class RecuperarPedido(BaseModel):
    identificador: str = Field(min_length=3, max_length=254)


class RecuperarResposta(BaseModel):
    desafio_id: UUID
    reenviar_em_segundos: int


class RecuperarConcluir(BaseModel):
    desafio_id: UUID
    codigo: str = Field(pattern=r"^\d{6}$")
    nova_palavra_passe: SecretStr = Field(max_length=256)


class ConviteAbrir(BaseModel):
    """RF-BKO-07: o token vem do fragmento da ligação do e-mail (nunca no URL do pedido)."""

    token: str = Field(min_length=20, max_length=100)


class ConviteInfo(BaseModel):
    nome: str
    email: str
    otpauth_uri: str  # para o QR da aplicação autenticadora
    expira_em: datetime


class ConviteAceitar(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    palavra_passe: SecretStr = Field(max_length=256)
    codigo_totp: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")


class ValidacaoDoPerfil(BaseModel):
    """RF-ONB-05, mockups 06 e 16."""

    estado: str  # pendente | aprovada | rejeitada | expirada
    banco_nome: str
    pedido_em: datetime
    prazo_decisao: date
    decidido_em: datetime | None
    salario_validado: int | None  # cêntimos
    expira_em: datetime | None  # "Revalidação até" (RF-ONB-04)
    motivo: str | None  # da rejeição


class Perfil(BaseModel):
    id: UUID
    nome_completo: str
    email: EmailStr
    email_verificado: bool
    telefone: str
    conta_mascarada: str | None
    validacao: ValidacaoDoPerfil | None
