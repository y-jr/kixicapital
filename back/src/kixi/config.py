import base64
import binascii
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SEGREDOS_DE_EXEMPLO = ("trocar", "gerar", "exemplo", "changeme")
# Chave de dev da fila do gateway (docs/contrato-fila-gateway.md): igual nos dois lados para o
# ambiente local funcionar sem configuração. Fora de dev é recusada.
CHAVE_FILA_DEV = base64.b64encode(b"kixi-dev-chave-fila-gateway-32b!").decode("ascii")


def _chave_32_bytes(valor: str) -> bool:
    try:
        return len(base64.b64decode(valor, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


class Settings(BaseSettings):
    """Configuração por variáveis de ambiente (prefixo KIXI_). Segredos vêm do Vault em produção."""

    model_config = SettingsConfigDict(env_prefix="KIXI_", env_file=".env", extra="ignore")

    # Obrigatório, sem valor por omissão: se faltar na VPS, a app não arranca, em vez de
    # assumir "dev" e usar as chaves de exemplo (revisão de segurança S0, passo 3).
    ambiente: Literal["dev", "staging", "producao"]
    database_url: str = "postgresql+asyncpg://kixi:kixi@localhost:5432/kixi"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "kixi-ficheiros"

    jwt_segredo: SecretStr = SecretStr("trocar-em-dev")  # 32 bytes em base64 fora de dev
    jwt_emissor: str = "kixi-api"
    jwt_audiencia: str = "kixi"
    jwt_minutos_acesso: int = 15  # RNF-08
    jwt_dias_refresh: int = 7
    # 32 bytes em base64 fora de dev (`python -c "import os,base64;print(base64.b64encode(
    # os.urandom(32)).decode())"`). Em dev, qualquer texto serve (deriva-se uma chave).
    chave_cifragem_campos: SecretStr = SecretStr("trocar-em-dev")  # BI, NIF, n.º de conta
    chave_hmac_pesquisa: SecretStr = SecretStr("trocar-em-dev-hmac")  # bi_hash, numero_hash
    # Envelope AES-256-GCM das mensagens com o gateway bancário (contrato da fila, RNF-07):
    # 32 bytes em base64, a mesma que GATEWAY_CHAVE_FILA no gateway.
    chave_fila_gateway: SecretStr = SecretStr(CHAVE_FILA_DEV)
    # Contas de destino das transferências do FLG (RF-LIQ-07): JSON {"KIXI": "<conta
    # operacional>", "<código do banco>": "<conta para a comissão>"}. Segredo (Vault).
    # A confirmar com o banco de custódia e com cada banco. Em dev, sem valor, usa-se uma
    # conta fictícia.
    contas_destino: SecretStr = SecretStr("{}")

    # Mensagens (RF-AUT-02, RF-NOT). Fornecedor de SMS a confirmar com a equipa Kixi; em dev
    # os SMS vão para o Mailpit como e-mail, para se verem sem registar códigos em logs.
    sms_driver: str = "mailpit"  # mailpit | nenhum (fornecedor real: a definir)
    smtp_host: str = "localhost"
    smtp_porta: int = 1025
    email_remetente: str = "Kixi Capital <nao-responder@kixicapital.ao>"
    url_app: str = "http://localhost:8080"  # ligações nos e-mails (verificação)

    cors_origens: list[str] = Field(default_factory=lambda: ["http://localhost:8080"])
    fuso_horario: str = "Africa/Luanda"

    @model_validator(mode="after")
    def _segredos_fortes_fora_de_dev(self) -> Self:
        """Fora de dev, recusa arrancar com segredos de exemplo, curtos ou repetidos."""
        if self.ambiente == "dev":
            return self
        segredos = {
            "KIXI_JWT_SEGREDO": self.jwt_segredo.get_secret_value(),
            "KIXI_CHAVE_CIFRAGEM_CAMPOS": self.chave_cifragem_campos.get_secret_value(),
            "KIXI_CHAVE_HMAC_PESQUISA": self.chave_hmac_pesquisa.get_secret_value(),
        }
        for nome, valor in segredos.items():
            if not _chave_32_bytes(valor) or any(x in valor.lower() for x in _SEGREDOS_DE_EXEMPLO):
                raise ValueError(f"{nome} tem de ser uma chave aleatória de 32 bytes em base64")
        if len(set(segredos.values())) != len(segredos):
            raise ValueError("as chaves do JWT, da cifragem e do HMAC têm de ser diferentes")
        fila = self.chave_fila_gateway.get_secret_value()
        if not _chave_32_bytes(fila) or fila == CHAVE_FILA_DEV:
            raise ValueError(
                "KIXI_CHAVE_FILA_GATEWAY tem de ser uma chave aleatória de 32 bytes em base64"
            )
        if fila in segredos.values():
            raise ValueError("a chave da fila tem de ser diferente das outras chaves")
        if self.sms_driver == "mailpit":
            raise ValueError("KIXI_SMS_DRIVER=mailpit só é permitido em dev")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # os valores vêm do ambiente (KIXI_*)
