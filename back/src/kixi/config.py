import base64
import binascii
import ipaddress
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SEGREDOS_DE_EXEMPLO = ("trocar", "gerar", "exemplo", "changeme")
# Chave de dev da fila do gateway (docs/contrato-fila-gateway.md): igual nos dois lados para o
# ambiente local funcionar sem configuração. Fora de dev é recusada.
CHAVE_FILA_DEV = base64.b64encode(b"kixi-dev-chave-fila-gateway-32b!").decode("ascii")


_CODIGO_DESTINO = re.compile(r"[A-Z0-9]{2,10}")
_NUMERO_CONTA = re.compile(r"\d{6,25}")
CONTA_KIXI = "KIXI"


def ler_contas_destino(texto: str) -> dict[str, str]:
    """`KIXI_CONTAS_DESTINO`: um objeto JSON {"KIXI": "<conta>", "<código do banco>":
    "<conta>"}, com os códigos em `[A-Z0-9]{2,10}` e as contas só com 6 a 25 algarismos.
    Lança ValueError se não respeitar o esquema (sem mostrar os números)."""
    try:
        contas = json.loads(texto or "{}")
    except ValueError as exc:
        raise ValueError("KIXI_CONTAS_DESTINO não é JSON válido") from exc
    if not isinstance(contas, dict):
        raise ValueError("KIXI_CONTAS_DESTINO tem de ser um objeto JSON")
    for codigo, conta in contas.items():
        if not (isinstance(codigo, str) and _CODIGO_DESTINO.fullmatch(codigo)):
            raise ValueError("KIXI_CONTAS_DESTINO tem um código de banco inválido")
        if not (isinstance(conta, str) and _NUMERO_CONTA.fullmatch(conta)):
            raise ValueError(f"KIXI_CONTAS_DESTINO: a conta de {codigo} não é válida")
    return dict(contas)


def origem_publica_https(origem: str) -> bool:
    """`https://nome.dominio[:porta]`, sem caminho, sem localhost e sem IP (B1, pós-S6)."""
    partes = urlsplit(origem.strip())
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or not host or partes.path not in ("", "/"):
        return False
    if partes.query or partes.fragment or partes.username or partes.password:
        return False
    if host == "localhost" or host.endswith((".localhost", ".local")) or "." not in host:
        return False
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return True
    return False


def _chave_32_bytes(valor: str) -> bool:
    try:
        return len(base64.b64decode(valor, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


# Chave de dev da selagem da auditoria. Fora de dev é recusada.
CHAVE_SELO_DEV = base64.b64encode(b"kixi-dev-chave-selo-auditoria-32").decode("ascii")


def chave_selo_valida(valor: str, outras: tuple[str, ...] = ()) -> bool:
    """32 bytes em base64, nem a de dev nem de exemplo, e diferente das outras chaves."""
    return (
        _chave_32_bytes(valor)
        and valor != CHAVE_SELO_DEV
        and not any(x in valor.lower() for x in _SEGREDOS_DE_EXEMPLO)
        and valor not in {o for o in outras if o}
    )


class Settings(BaseSettings):
    """Configuração por variáveis de ambiente (prefixo KIXI_). Segredos vêm do Vault em produção."""

    # Na VPS, os segredos podem chegar como ficheiros (Docker secrets, escritos pelo Vault Agent)
    # em /run/secrets/KIXI_<NOME>, em vez de variáveis visíveis no `docker inspect` (RNF-10).
    model_config = SettingsConfigDict(
        env_prefix="KIXI_",
        env_file=".env",
        extra="ignore",
        secrets_dir="/run/secrets" if Path("/run/secrets").is_dir() else None,
    )

    # Obrigatório, sem valor por omissão: se faltar na VPS, a app não arranca, em vez de
    # assumir "dev" e usar as chaves de exemplo (revisão de segurança S0, passo 3).
    ambiente: Literal["dev", "staging", "producao"]
    database_url: str = "postgresql+asyncpg://kixi:kixi@localhost:5432/kixi"
    # Pool por processo do Uvicorn (RNF-03): fixo, para não abrir e fechar ligações sob carga.
    # workers × (pool + extra) tem de caber no max_connections do Postgres.
    db_pool_size: int = 10
    db_max_overflow: int = 5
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
    # Rotação (contrato v1.1): a chave anterior continua a abrir mensagens até sair.
    chave_fila_gateway_anterior: SecretStr | None = None
    # Selagem da auditoria (RNF-12; `auditoria/domain.py`; revisão pós-S6, M2 e M3).
    # SÓ O WORKER (e quem verifica, na CLI) recebe estas variáveis: nunca o env_file da API.
    # A API arranca sem elas e não as usa.
    # - HMAC: 32 bytes em base64, diferente das outras. Sem ela, fora de dev, a selagem e a
    #   verificação recusam-se a correr (em dev usa-se `CHAVE_SELO_DEV`). Perdê-la impede
    #   verificar os selos já feitos: guardar no Vault com cópia de segurança.
    chave_selo_auditoria: SecretStr | None = None
    # - Ligação do papel `kixi_selador` (só SELECT na auditoria, INSERT nos selos; ver
    #   infra/postgres/permissoes.sql). O kixi_app (API) já não insere selos. Obrigatória fora
    #   de dev para selar; em dev, sem ela, usa-se `database_url`.
    database_url_selo: SecretStr | None = None
    # - Âncora externa (M3): no fim de cada selagem com selos novos (e de hora a hora), POST
    #   JSON {numero, hash, ...} do último selo para este URL, fora da VPS (HTTPS fora de dev;
    #   opcional). `ancora_auditoria_token` vai como `Authorization: Bearer`.
    ancora_auditoria_url: str | None = None
    ancora_auditoria_token: SecretStr | None = None
    # Contas de destino das transferências do FLG (RF-LIQ-07): JSON {"KIXI": "<conta
    # operacional>", "<código do banco>": "<conta para a comissão>"}. Segredo (Vault).
    # A confirmar com o banco de custódia e com cada banco. Fora de dev, valida-se o esquema
    # no arranque (`ler_contas_destino`, com a conta KIXI) e, na app, que há uma conta por
    # banco ativo. Em dev, sem nenhuma conta configurada, usa-se uma conta fictícia.
    # TODO(RF-BKO-03): passar para `parametros`, versionadas e com quatro olhos, quando
    # existir o O10.
    contas_destino: SecretStr = SecretStr("{}")

    # Mensagens (RF-AUT-02, RF-NOT). Fornecedor de SMS a confirmar com a equipa Kixi; em dev
    # os SMS vão para o Mailpit como e-mail, para se verem sem registar códigos em logs.
    sms_driver: str = "mailpit"  # mailpit | nenhum (fornecedor real: a definir)
    smtp_host: str = "localhost"
    smtp_porta: int = 1025
    email_remetente: str = "Kixi Capital <nao-responder@kixicapital.ao>"
    url_app: str = "http://localhost:8080"  # ligações nos e-mails (verificação)
    # Ligações nos avisos aos operadores (RF-NOT): só o id, nunca dados pessoais.
    url_backoffice: str = "http://localhost:8082"
    url_portal_banco: str = "http://localhost:8081"
    # Push (RF-NOT-02): FCM HTTP v1 com uma conta de serviço. Projeto Firebase e parecer do
    # DPO a confirmar. Com `fcm` sem credenciais válidas, o push fica indisponível (como
    # `nenhum`): as notificações push acabam `falhou` com `canal_indisponivel`.
    push_driver: Literal["nenhum", "fcm"] = "nenhum"
    fcm_projeto_id: str = ""  # KIXI_FCM_PROJETO_ID
    # A chave JSON da conta de serviço (Vault), ou o caminho de um ficheiro com ela (ex.: um
    # secret do Docker). Precisa só do papel "Firebase Cloud Messaging API Admin".
    fcm_conta_servico: SecretStr | None = None  # KIXI_FCM_CONTA_SERVICO
    fcm_conta_servico_ficheiro: str | None = None  # KIXI_FCM_CONTA_SERVICO_FICHEIRO

    # RNF-14: métricas do worker Celery para o Prometheus (`kixi.workers.metricas`), só na
    # rede interna: no compose, KIXI_METRICAS_ENDERECO=0.0.0.0 e a porta sem `ports:`.
    # 0 desliga. Com o pool prefork, também PROMETHEUS_MULTIPROC_DIR (tmpfs vazio).
    metricas_porta: int = 9101
    metricas_endereco: str = "127.0.0.1"
    # TC-14: o desequilíbrio do razão alerta em menos de 5 min. Com a verificação de N em N
    # minutos e o scrape do Prometheus (≤ 30 s), o pior caso é N + 0,5 min: N ≤ 4. A
    # confirmar (2 min; a consulta mede-se no TC-22).
    balancete_intervalo_minutos: int = Field(default=2, ge=1, le=4)

    # Origens das apps web com acesso CORS (nunca "*"). Em dev, as três apps Flutter em
    # localhost (com credenciais: o cookie do refresh token vai entre portas). Fora de dev,
    # sem credenciais (revisão de segurança pós-S6, A1): as apps chamam a API na própria
    # origem (/api/* no Caddy); só https:// e sem localhost nem IPs (B1). Sem valor
    # explícito fora de dev, fica vazia (o valor de dev nunca passa para staging/produção).
    cors_origens: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:8080",
            "http://localhost:8081",
            "http://localhost:8082",
        ]
    )
    # Atributo `Secure` do cookie do refresh token da web (`__Host-kixi_refresh`). O Chrome,
    # o Edge e o Firefox aceitam cookies `Secure` vindos de http://localhost; só em dev se
    # pode desligar (ex.: Safari em http://localhost), e então o cookie chama-se
    # `kixi_refresh` (o prefixo `__Host-` exige `Secure`). Fora de dev é sempre `Secure`.
    cookie_refresh_seguro: bool = True
    fuso_horario: str = "Africa/Luanda"

    @model_validator(mode="after")
    def _cors_e_cookie(self) -> Self:
        """Origens CORS explícitas; fora de dev, só https públicas e o cookie `Secure`."""
        if any(o.strip() == "*" for o in self.cors_origens):
            raise ValueError("KIXI_CORS_ORIGENS não pode ter '*'")
        if self.ambiente == "dev":
            return self
        if "cors_origens" not in self.model_fields_set:
            self.cors_origens = []
        for origem in self.cors_origens:
            if not origem_publica_https(origem):
                raise ValueError(
                    "KIXI_CORS_ORIGENS fora de dev só aceita origens https:// com nome de "
                    "domínio (sem localhost nem IPs)"
                )
        if not self.cookie_refresh_seguro:
            raise ValueError("KIXI_COOKIE_REFRESH_SEGURO=false só é permitido em dev")
        return self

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
        anterior = (
            self.chave_fila_gateway_anterior.get_secret_value()
            if self.chave_fila_gateway_anterior
            else ""
        )
        if anterior and (
            not _chave_32_bytes(anterior)
            or anterior == CHAVE_FILA_DEV
            or anterior in (*segredos.values(), fila)
        ):
            raise ValueError("KIXI_CHAVE_FILA_GATEWAY_ANTERIOR tem de ser outra chave de 32 bytes")
        selo = self.chave_selo_auditoria.get_secret_value() if self.chave_selo_auditoria else ""
        if selo and not chave_selo_valida(selo, (*segredos.values(), fila, anterior)):
            raise ValueError(
                "KIXI_CHAVE_SELO_AUDITORIA tem de ser uma chave aleatória de 32 bytes em base64,"
                " diferente das outras"
            )
        if self.ancora_auditoria_url and not self.ancora_auditoria_url.startswith("https://"):
            raise ValueError("KIXI_ANCORA_AUDITORIA_URL tem de ser HTTPS fora de dev")
        if self.database_url_selo and (
            self.database_url_selo.get_secret_value() == self.database_url
        ):
            raise ValueError("KIXI_DATABASE_URL_SELO tem de ser a do kixi_selador, não a da API")
        if CONTA_KIXI not in ler_contas_destino(self.contas_destino.get_secret_value()):
            raise ValueError("KIXI_CONTAS_DESTINO tem de ter a conta KIXI")
        if self.sms_driver == "mailpit":
            raise ValueError("KIXI_SMS_DRIVER=mailpit só é permitido em dev")
        return self

    @model_validator(mode="after")
    def _apps_web_fora_de_dev(self) -> Self:
        """Fora de dev, as três apps web são origens https públicas e distintas: a sessão web
        liga cada cookie à app de onde vem (`identidade/sessao_web.py`, A1 da revisão
        pós-S6). Valida-se depois dos segredos (as mensagens destes vêm primeiro)."""
        if self.ambiente == "dev":
            return self
        urls = {
            "KIXI_URL_APP": self.url_app,
            "KIXI_URL_PORTAL_BANCO": self.url_portal_banco,
            "KIXI_URL_BACKOFFICE": self.url_backoffice,
        }
        for nome, url in urls.items():
            if not origem_publica_https(url):
                raise ValueError(
                    f"{nome} fora de dev tem de ser https:// com nome de domínio, sem caminho "
                    "(sem localhost nem IPs)"
                )
        if len({url.strip().rstrip("/").lower() for url in urls.values()}) != len(urls):
            raise ValueError(
                "KIXI_URL_APP, KIXI_URL_PORTAL_BANCO e KIXI_URL_BACKOFFICE têm de ser distintas"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # os valores vêm do ambiente (KIXI_*)
