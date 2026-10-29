from datetime import date
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, SecretStr


class RegistoPedido(BaseModel):
    nome_completo: str = Field(min_length=3, max_length=200)
    data_nascimento: date
    bilhete_identidade: str = Field(pattern=r"^\d{9}[A-Z]{2}\d{3}$")
    nif: str = Field(min_length=9, max_length=14)
    telefone: str = Field(pattern=r"^\+?244?\d{9}$")
    email: EmailStr
    banco_id: UUID
    numero_conta: str = Field(pattern=r"^\d{6,25}$")
    palavra_passe: SecretStr = Field(min_length=8)
    aceita_termos_versao: str  # RF-AUT-06
    aceita_partilha_com_banco: bool
    aceita_debito_autorizado: bool


class OtpVerificar(BaseModel):
    canal: str = Field(pattern="^(sms|email)$")
    codigo: str = Field(pattern=r"^\d{6}$")


class LoginPedido(BaseModel):
    identificador: str  # e-mail ou telefone
    palavra_passe: SecretStr


class DesafioDoisFatores(BaseModel):
    desafio_id: UUID
    metodo: str  # totp | sms


class Tokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expira_em_segundos: int


class RecuperarPedido(BaseModel):
    identificador: str


class Perfil(BaseModel):
    id: UUID
    nome_completo: str
    email: EmailStr
    telefone: str
    banco_id: UUID
    estado_validacao: str  # pendente | aprovado | rejeitado
