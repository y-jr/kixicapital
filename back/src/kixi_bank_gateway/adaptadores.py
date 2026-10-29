"""Adaptador por banco atrás de uma interface comum (RF-BAN-02).

Hoje: ficheiros por SFTP assinados com PGP. Amanhã: API do banco ou EMIS, sem tocar no
resto do sistema. Credenciais e chaves vêm do Vault, nunca do código (RNF-10).
"""

from typing import Protocol


class AdaptadorBanco(Protocol):
    codigo_banco: str

    def enviar(self, nome: str, conteudo: bytes) -> None:
        """Assina e envia um lote."""
        ...

    def recolher_retornos(self) -> list[tuple[str, bytes]]:
        """Lista e descarrega ficheiros de retorno novos, verificando a assinatura."""
        ...


class AdaptadorSftp:
    """Implementação SFTP + PGP. Depende do extra `gateway` (paramiko, python-gnupg)."""

    def __init__(self, codigo_banco: str, host: str, porta: int, utilizador: str,
                 pasta_envio: str = "/entrada", pasta_retorno: str = "/saida") -> None:
        self.codigo_banco = codigo_banco
        self.host = host
        self.porta = porta
        self.utilizador = utilizador
        self.pasta_envio = pasta_envio
        self.pasta_retorno = pasta_retorno

    def enviar(self, nome: str, conteudo: bytes) -> None:
        raise NotImplementedError("RF-BAN-01")

    def recolher_retornos(self) -> list[tuple[str, bytes]]:
        raise NotImplementedError("RF-BAN-01")
