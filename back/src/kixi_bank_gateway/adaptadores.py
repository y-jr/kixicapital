"""Transporte por banco atrás de uma interface comum (RF-BAN-02).

Hoje: SFTP (`AdaptadorSftp`). Amanhã: API do banco ou EMIS, sem tocar no resto do gateway.
O adaptador só transporta bytes; a assinatura PGP e o formato ficam em `pgp.py` e `formato.py`.

A recolha de retornos tem três passos separados, para nunca perder um ficheiro:
`listar_retornos` → `descarregar` → (o serviço arquiva e publica) → `marcar_processado`.
Se o processo cair a meio, o ficheiro volta a ser trazido e o backend ignora-o pelo sha256 (TC-09).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hmac
import io
import posixpath
import re
import secrets
import socket
import stat
from typing import Protocol

import paramiko

from .config import ConfigBanco

# Nomes aceites: entram em caminhos SFTP e em chaves do arquivo.
RE_NOME_FICHEIRO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SUFIXO_TEMPORARIO = ".part"
TAMANHO_MAX_PROCESSADO = 64 * 1024 * 1024


class ErroTransporte(RuntimeError):
    """Falha de ligação ou de operação. `str(exc)` é um código curto (sem dados pessoais)."""


class ChaveHostInvalida(ErroTransporte):
    """O servidor não apresentou a chave de host configurada (possível intermediário)."""


class EnvioFalhado(ErroTransporte):
    """O ficheiro final NÃO está no servidor: falhou antes do rename, ou o `stat` confirmou."""


class EnvioIncerto(ErroTransporte):
    """Não se sabe se o ficheiro final ficou no servidor (o banco pode tê-lo). Não repetir."""


def nome_valido(nome: str) -> bool:
    return bool(RE_NOME_FICHEIRO.fullmatch(nome)) and not nome.endswith(SUFIXO_TEMPORARIO)


class AdaptadorBanco(Protocol):
    codigo_banco: str

    def enviar(self, nome: str, conteudo: bytes) -> None:
        """Escreve o ficheiro na pasta de envio do banco, de forma atómica.

        Numa falha levanta `EnvioFalhado` (o ficheiro final não existe) ou `EnvioIncerto`
        (não se sabe); qualquer outro `ErroTransporte` é tratado como incerto.
        """
        ...

    def listar_retornos(self) -> list[str]:
        """Nomes dos ficheiros de retorno ainda não processados (por ordem)."""
        ...

    def descarregar(self, nome: str) -> bytes: ...

    def marcar_processado(self, nome: str) -> None:
        """Tira o ficheiro da pasta de retorno para não voltar a ser trazido."""
        ...

    def fechar(self) -> None: ...


class AdaptadorMemoria:
    """Para testes: pastas em memória."""

    def __init__(self, codigo_banco: str, *, tamanho_max: int | None = None) -> None:
        self.codigo_banco = codigo_banco
        self.enviados: dict[str, bytes] = {}
        self.retornos: dict[str, bytes] = {}
        self.processados: dict[str, bytes] = {}
        self.envios_feitos = 0
        self.falhar_envio: ErroTransporte | None = None
        self.tamanho_max = tamanho_max

    def enviar(self, nome: str, conteudo: bytes) -> None:
        if self.falhar_envio is not None:
            raise self.falhar_envio
        if not nome_valido(nome):
            raise EnvioFalhado("nome_invalido")
        self.enviados[nome] = conteudo
        self.envios_feitos += 1

    def colocar_retorno(self, nome: str, conteudo: bytes) -> None:
        self.retornos[nome] = conteudo

    def listar_retornos(self) -> list[str]:
        return sorted(n for n in self.retornos if nome_valido(n))

    def descarregar(self, nome: str) -> bytes:
        conteudo = self.retornos[nome]
        if self.tamanho_max is not None and len(conteudo) > self.tamanho_max:
            raise ErroTransporte("ficheiro_grande")
        return conteudo

    def marcar_processado(self, nome: str) -> None:
        self.processados[nome] = self.retornos.pop(nome)

    def listar_processados(self) -> list[str]:
        return sorted(self.processados)

    def ler_processado(self, nome: str) -> bytes:
        return self.processados[nome]

    def fechar(self) -> None:
        pass


# --- SFTP ---------------------------------------------------------------------------------------

_TIPOS_ALGORITMO = {
    "ssh-rsa": ("rsa-sha2-512", "rsa-sha2-256", "ssh-rsa"),
}


def chave_host_de_texto(texto: str) -> paramiko.PKey:
    """`ssh-ed25519 AAAA…` ou uma linha de known_hosts (`[host]:porta ssh-ed25519 AAAA…`)."""
    partes = texto.split()
    if partes and not partes[0].startswith(("ssh-", "ecdsa-", "sk-")):
        partes = partes[1:]
    if len(partes) < 2:
        raise ValueError("chave de host mal formada")
    try:
        return paramiko.PKey.from_type_string(partes[0], base64.b64decode(partes[1]))
    except (binascii.Error, paramiko.SSHException, ValueError) as exc:
        raise ValueError("chave de host mal formada") from exc


def texto_de_chave_host(chave: paramiko.PKey) -> str:
    return f"{chave.get_name()} {chave.get_base64()}"


def mesma_chave(a: paramiko.PKey, b: paramiko.PKey) -> bool:
    return a.get_name() == b.get_name() and hmac.compare_digest(a.asbytes(), b.asbytes())


def _chave_privada(texto: str, senha: str | None) -> paramiko.PKey:
    for classe in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return classe.from_private_key(io.StringIO(texto), password=senha)
        except (paramiko.SSHException, ValueError):
            continue
    raise ErroTransporte("chave_ssh_invalida")


class AdaptadorSftp:
    """SFTP com a chave de host fixada (nada de `AutoAddPolicy`) e escrita atómica.

    `inverter=True` dá a visão do banco (simulador): escreve na pasta de retorno e lê da de envio.
    """

    def __init__(
        self,
        config: ConfigBanco,
        *,
        timeout: float = 30.0,
        tamanho_max: int | None = None,
        inverter: bool = False,
    ) -> None:
        self.codigo_banco = config.codigo
        self._config = config
        self._timeout = timeout
        self._tamanho_max = tamanho_max
        self._esperada = chave_host_de_texto(config.chave_host)
        if inverter:
            self._pasta_escrita = config.pasta_retorno
            self._pasta_leitura = config.pasta_envio
            self._pasta_processados = posixpath.join(config.pasta_envio, "processados")
        else:
            self._pasta_escrita = config.pasta_envio
            self._pasta_leitura = config.pasta_retorno
            self._pasta_processados = config.pasta_processados
        self._transporte: paramiko.Transport | None = None
        self._cliente: paramiko.SFTPClient | None = None

    def __repr__(self) -> str:
        return f"AdaptadorSftp({self.codigo_banco!r})"

    # --- ligação -----------------------------------------------------------------------------

    def _ligar(self) -> paramiko.SFTPClient:
        if self._cliente is None:
            self._cliente = self._abrir_cliente()
        return self._cliente

    def _abrir_cliente(self) -> paramiko.SFTPClient:
        cfg = self._config
        try:
            sock = socket.create_connection((cfg.host, cfg.porta), timeout=self._timeout)
        except OSError as exc:
            raise ErroTransporte("ligacao_falhou") from exc
        transporte = paramiko.Transport(sock)
        try:
            transporte.banner_timeout = self._timeout
            transporte.auth_timeout = self._timeout
            opcoes = transporte.get_security_options()
            preferidos = _TIPOS_ALGORITMO.get(
                self._esperada.get_name(), (self._esperada.get_name(),)
            )
            suportados = tuple(t for t in preferidos if t in opcoes.key_types)
            if suportados:
                opcoes.key_types = suportados
            transporte.start_client(timeout=self._timeout)
            recebida = transporte.get_remote_server_key()
            if not mesma_chave(recebida, self._esperada):
                raise ChaveHostInvalida("chave_host_invalida")
            if cfg.chave_ssh:
                transporte.auth_publickey(
                    cfg.utilizador, _chave_privada(cfg.chave_ssh, cfg.senha_chave_ssh)
                )
            else:
                transporte.auth_password(cfg.utilizador, cfg.senha or "")
            if not transporte.is_authenticated():
                raise ErroTransporte("autenticacao_falhou")
            cliente = paramiko.SFTPClient.from_transport(transporte)
            if cliente is None:
                raise ErroTransporte("sftp_indisponivel")
            cliente.get_channel().settimeout(self._timeout)
        except ErroTransporte:
            transporte.close()
            raise
        except (paramiko.SSHException, OSError, EOFError) as exc:
            transporte.close()
            codigo = (
                "autenticacao_falhou"
                if isinstance(exc, paramiko.AuthenticationException)
                else "ssh_falhou"
            )
            raise ErroTransporte(codigo) from exc
        self._transporte = transporte
        return cliente

    def fechar(self) -> None:
        with contextlib.suppress(OSError, paramiko.SSHException, EOFError):
            if self._cliente is not None:
                self._cliente.close()
            if self._transporte is not None:
                self._transporte.close()
        self._cliente = self._transporte = None

    # --- operações ---------------------------------------------------------------------------

    def enviar(self, nome: str, conteudo: bytes) -> None:
        """Escreve num `.part` e só depois renomeia. Distingue `falhado` de `incerto` (A1)."""
        if not nome_valido(nome):
            raise EnvioFalhado("nome_invalido")
        try:
            sftp = self._ligar()
        except ErroTransporte as exc:
            raise EnvioFalhado(str(exc)) from exc  # nada foi escrito
        final = posixpath.join(self._pasta_escrita, nome)
        temporario = posixpath.join(
            self._pasta_escrita, f".{nome}.{secrets.token_hex(4)}{SUFIXO_TEMPORARIO}"
        )
        try:
            with sftp.open(temporario, "wb") as f:
                f.write(conteudo)
            if sftp.stat(temporario).st_size != len(conteudo):
                raise ErroTransporte("escrita_incompleta")
        except (ErroTransporte, OSError, paramiko.SSHException, EOFError) as exc:
            # Antes do rename, o nome final nunca existiu: o banco só vê ficheiros completos.
            self._apagar(sftp, temporario)
            codigo = str(exc) if isinstance(exc, ErroTransporte) else "escrita_falhou"
            raise EnvioFalhado(codigo) from exc
        try:
            self._renomear(sftp, temporario, final)
        except (OSError, paramiko.SSHException, EOFError) as exc:
            estado = self._estado_final(final, len(conteudo))
            if estado is True:
                return  # o rename aconteceu; só a resposta se perdeu
            if estado is False:
                self._apagar_sem_ligacao_nova(temporario)
                raise EnvioFalhado("rename_falhou") from exc
            raise EnvioIncerto("estado_desconhecido") from exc

    def _estado_final(self, caminho: str, tamanho: int) -> bool | None:
        """`stat` do nome final depois de uma falha: True (está, completo), False (não está),
        None (não se consegue confirmar, ou está com outro tamanho). Tenta uma ligação nova."""
        for _ in range(2):
            try:
                atributos = self._ligar().stat(caminho)
            except FileNotFoundError:
                return False
            except (ErroTransporte, OSError, paramiko.SSHException, EOFError):
                self.fechar()
                continue
            return True if atributos.st_size == tamanho else None
        return None

    def _apagar_sem_ligacao_nova(self, caminho: str) -> None:
        if self._cliente is not None:
            self._apagar(self._cliente, caminho)

    def listar_retornos(self) -> list[str]:
        sftp = self._ligar()
        try:
            entradas = sftp.listdir_attr(self._pasta_leitura)
        except (OSError, paramiko.SSHException, EOFError) as exc:
            raise ErroTransporte("listagem_falhou") from exc
        return sorted(
            e.filename
            for e in entradas
            if e.st_mode is not None and stat.S_ISREG(e.st_mode) and nome_valido(e.filename)
        )

    def descarregar(self, nome: str) -> bytes:
        if not nome_valido(nome):
            raise ErroTransporte("nome_invalido")
        sftp = self._ligar()
        caminho = posixpath.join(self._pasta_leitura, nome)
        try:
            tamanho = sftp.stat(caminho).st_size or 0
            if self._tamanho_max is not None and tamanho > self._tamanho_max:
                raise ErroTransporte("ficheiro_grande")
            with sftp.open(caminho, "rb") as f:
                if self._tamanho_max is None:
                    f.prefetch(tamanho)
                    return bytes(f.read())
                # Lê no máximo limite + 1 bytes (L2): o tamanho do stat pode mentir ou crescer.
                limite = self._tamanho_max + 1
                f.prefetch(min(tamanho, limite))
                dados = bytes(f.read(limite))
            if len(dados) > self._tamanho_max:
                raise ErroTransporte("ficheiro_grande")
            return dados
        except ErroTransporte:
            raise
        except (OSError, paramiko.SSHException, EOFError) as exc:
            raise ErroTransporte("leitura_falhou") from exc

    # --- só para o simulador (visão do banco): lotes já tratados ----------------------------

    def listar_processados(self) -> list[str]:
        sftp = self._ligar()
        try:
            if not self._existe(sftp, self._pasta_processados):
                return []
            entradas = sftp.listdir_attr(self._pasta_processados)
        except (OSError, paramiko.SSHException, EOFError) as exc:
            raise ErroTransporte("listagem_falhou") from exc
        return sorted(
            e.filename
            for e in entradas
            if e.st_mode is not None and stat.S_ISREG(e.st_mode) and nome_valido(e.filename)
        )

    def ler_processado(self, nome: str) -> bytes:
        if not nome_valido(nome):
            raise ErroTransporte("nome_invalido")
        try:
            with self._ligar().open(posixpath.join(self._pasta_processados, nome), "rb") as f:
                limite = (self._tamanho_max or TAMANHO_MAX_PROCESSADO) + 1
                dados = bytes(f.read(limite))
        except (OSError, paramiko.SSHException, EOFError) as exc:
            raise ErroTransporte("leitura_falhou") from exc
        if len(dados) >= limite:
            raise ErroTransporte("ficheiro_grande")
        return dados

    def marcar_processado(self, nome: str) -> None:
        if not nome_valido(nome):
            raise ErroTransporte("nome_invalido")
        sftp = self._ligar()
        try:
            if not self._existe(sftp, self._pasta_processados):
                sftp.mkdir(self._pasta_processados)
            destino = posixpath.join(self._pasta_processados, nome)
            if self._existe(sftp, destino):
                destino = f"{destino}.{secrets.token_hex(4)}"  # o banco repetiu o nome
            self._renomear(sftp, posixpath.join(self._pasta_leitura, nome), destino)
        except (OSError, paramiko.SSHException, EOFError) as exc:
            raise ErroTransporte("mover_falhou") from exc

    @staticmethod
    def _renomear(sftp: paramiko.SFTPClient, origem: str, destino: str) -> None:
        try:
            sftp.posix_rename(origem, destino)  # atómico e substitui (extensão do OpenSSH)
        except (OSError, paramiko.SSHException):
            sftp.rename(origem, destino)

    @staticmethod
    def _existe(sftp: paramiko.SFTPClient, caminho: str) -> bool:
        try:
            sftp.stat(caminho)
        except FileNotFoundError:
            return False
        return True

    @staticmethod
    def _apagar(sftp: paramiko.SFTPClient, caminho: str) -> None:
        with contextlib.suppress(OSError, paramiko.SSHException, EOFError):
            sftp.remove(caminho)
