from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração por variáveis de ambiente (prefixo KIXI_). Segredos vêm do Vault em produção."""

    model_config = SettingsConfigDict(env_prefix="KIXI_", env_file=".env", extra="ignore")

    ambiente: str = "dev"  # dev | staging | producao
    database_url: str = "postgresql+asyncpg://kixi:kixi@localhost:5432/kixi"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "kixi-ficheiros"

    jwt_segredo: SecretStr = SecretStr("trocar-em-dev")
    jwt_minutos_acesso: int = 15  # RNF-08
    jwt_dias_refresh: int = 7
    # 32 bytes em base64 fora de dev (`python -c "import os,base64;print(base64.b64encode(
    # os.urandom(32)).decode())"`). Em dev, qualquer texto serve (deriva-se uma chave).
    chave_cifragem_campos: SecretStr = SecretStr("trocar-em-dev")  # BI, NIF, n.º de conta
    chave_hmac_pesquisa: SecretStr = SecretStr("trocar-em-dev-hmac")  # bi_hash, numero_hash

    # Mensagens (RF-AUT-02, RF-NOT). Fornecedor de SMS a confirmar com a equipa Kixi; em dev
    # os SMS vão para o Mailpit como e-mail, para se verem sem registar códigos em logs.
    sms_driver: str = "mailpit"  # mailpit | nenhum (fornecedor real: a definir)
    smtp_host: str = "localhost"
    smtp_porta: int = 1025
    email_remetente: str = "Kixi Capital <nao-responder@kixicapital.ao>"
    url_app: str = "http://localhost:8080"  # ligações nos e-mails (verificação)

    cors_origens: list[str] = Field(default_factory=lambda: ["http://localhost:8080"])
    fuso_horario: str = "Africa/Luanda"


@lru_cache
def get_settings() -> Settings:
    return Settings()
