"""AdaptadorSftp com um cliente SFTP falso: `falhado` vs `incerto` (A1) e leitura limitada (L2)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from kixi_bank_gateway.adaptadores import (
    AdaptadorSftp,
    EnvioFalhado,
    EnvioIncerto,
    ErroTransporte,
)
from kixi_bank_gateway.config import ConfigBanco

CHAVE_HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
CONFIG = ConfigBanco(
    codigo="BAI",
    host="sftp.invalid",
    porta=22,
    utilizador="banco",
    chave_host=CHAVE_HOST,
    pgp_chave_publica="-",
    pgp_fingerprint="A" * 40,
    senha="banco",
)
NOME = "KIXI_BAI_contribuicoes_20261204_L1.csv.pgp"
FINAL = f"/entrada/{NOME}"


@dataclass
class Servidor:
    """O que está no disco do banco (partilhado entre ligações)."""

    ficheiros: dict[str, bytes] = field(default_factory=dict)


class _Escrita(io.BytesIO):
    def __init__(self, servidor: Servidor, caminho: str, falhar: bool) -> None:
        super().__init__()
        self._servidor, self._caminho, self._falhar = servidor, caminho, falhar

    def write(self, dados: Any) -> int:
        if self._falhar:
            raise OSError("disco cheio")
        return super().write(dados)

    def close(self) -> None:
        if not self.closed:
            self._servidor.ficheiros[self._caminho] = self.getvalue()
        super().close()


class _Leitura(io.BytesIO):
    pedidos: list[int | None]

    def prefetch(self, _tamanho: int | None = None) -> None:
        pass

    def read(self, n: int | None = -1) -> bytes:  # type: ignore[override]
        self.pedidos.append(n)
        return super().read(n)


class SftpFalso:
    def __init__(self, servidor: Servidor) -> None:
        self.servidor = servidor
        self.caido = False
        self.falhar_escrita = False
        self.modo_rename: str = "ok"  # ok | falha | executa_e_cai
        self.tamanho_mentido: int | None = None
        self.leituras: list[int | None] = []

    def _vivo(self) -> None:
        if self.caido:
            raise EOFError("ligação perdida")

    def open(self, caminho: str, modo: str) -> io.BytesIO:
        self._vivo()
        if "w" in modo:
            return _Escrita(self.servidor, caminho, self.falhar_escrita)
        leitura = _Leitura(self.servidor.ficheiros[caminho])
        leitura.pedidos = self.leituras
        return leitura

    def stat(self, caminho: str) -> SimpleNamespace:
        self._vivo()
        if caminho not in self.servidor.ficheiros:
            raise FileNotFoundError(caminho)
        tamanho = len(self.servidor.ficheiros[caminho])
        return SimpleNamespace(st_size=self.tamanho_mentido or tamanho)

    def posix_rename(self, origem: str, destino: str) -> None:
        self._vivo()
        if self.modo_rename == "falha":
            raise OSError("permissão negada")
        self.servidor.ficheiros[destino] = self.servidor.ficheiros.pop(origem)
        if self.modo_rename == "executa_e_cai":
            self.caido = True  # o servidor renomeou, mas a resposta perdeu-se
            raise EOFError("ligação perdida")

    def rename(self, origem: str, destino: str) -> None:
        self._vivo()
        if self.modo_rename == "falha":
            raise OSError("permissão negada")
        self.servidor.ficheiros[destino] = self.servidor.ficheiros.pop(origem)

    def remove(self, caminho: str) -> None:
        self._vivo()
        self.servidor.ficheiros.pop(caminho, None)

    def close(self) -> None:
        pass


def _adaptador(
    cliente: SftpFalso, *, nova_ligacao: SftpFalso | None = None, tamanho_max: int | None = None
) -> AdaptadorSftp:
    adaptador = AdaptadorSftp(CONFIG, tamanho_max=tamanho_max)
    adaptador._cliente = cliente  # type: ignore[assignment]

    def ligar_de_novo() -> Any:
        if nova_ligacao is None:
            raise ErroTransporte("ligacao_falhou")
        return nova_ligacao

    adaptador._abrir_cliente = ligar_de_novo  # type: ignore[method-assign]
    return adaptador


def test_envio_normal_nao_deixa_temporarios() -> None:
    servidor = Servidor()
    _adaptador(SftpFalso(servidor)).enviar(NOME, b"conteudo")
    assert servidor.ficheiros == {FINAL: b"conteudo"}


def test_a1_falha_no_rename_depois_de_escrever_e_falhado() -> None:
    servidor = Servidor()
    cliente = SftpFalso(servidor)
    cliente.modo_rename = "falha"
    with pytest.raises(EnvioFalhado, match="rename_falhou"):
        _adaptador(cliente).enviar(NOME, b"conteudo")
    assert FINAL not in servidor.ficheiros  # o stat confirmou que não está lá
    assert servidor.ficheiros == {}  # e o temporário foi apagado


def test_a1_queda_depois_do_rename_sem_poder_confirmar_e_incerto() -> None:
    servidor = Servidor()
    cliente = SftpFalso(servidor)
    cliente.modo_rename = "executa_e_cai"
    with pytest.raises(EnvioIncerto, match="estado_desconhecido"):
        _adaptador(cliente).enviar(NOME, b"conteudo")
    assert servidor.ficheiros == {FINAL: b"conteudo"}  # o banco tem-no: não se pode repetir


def test_a1_queda_depois_do_rename_confirmada_numa_ligacao_nova_e_enviado() -> None:
    servidor = Servidor()
    cliente = SftpFalso(servidor)
    cliente.modo_rename = "executa_e_cai"
    _adaptador(cliente, nova_ligacao=SftpFalso(servidor)).enviar(NOME, b"conteudo")
    assert servidor.ficheiros == {FINAL: b"conteudo"}


def test_a1_ficheiro_final_com_outro_tamanho_e_incerto() -> None:
    servidor = Servidor()
    cliente = SftpFalso(servidor)
    cliente.modo_rename = "executa_e_cai"
    nova = SftpFalso(servidor)
    nova.tamanho_mentido = 3
    with pytest.raises(EnvioIncerto):
        _adaptador(cliente, nova_ligacao=nova).enviar(NOME, b"conteudo")


def test_a1_falha_a_escrever_o_temporario_e_falhado() -> None:
    cliente = SftpFalso(Servidor())
    cliente.falhar_escrita = True
    with pytest.raises(EnvioFalhado, match="escrita_falhou"):
        _adaptador(cliente).enviar(NOME, b"conteudo")


def test_a1_sem_ligacao_e_falhado() -> None:
    adaptador = AdaptadorSftp(CONFIG)

    def sem_rede() -> Any:
        raise ErroTransporte("ligacao_falhou")

    adaptador._abrir_cliente = sem_rede  # type: ignore[method-assign]
    with pytest.raises(EnvioFalhado, match="ligacao_falhou"):
        adaptador.enviar(NOME, b"conteudo")


def test_l2_le_no_maximo_limite_mais_um_bytes() -> None:
    servidor = Servidor({"/saida/RET_1.csv.pgp": b"x" * 100})
    cliente = SftpFalso(servidor)
    cliente.tamanho_mentido = 3  # o stat diz 3 bytes, mas o ficheiro tem 100
    with pytest.raises(ErroTransporte, match="ficheiro_grande"):
        _adaptador(cliente, tamanho_max=10).descarregar("RET_1.csv.pgp")
    assert cliente.leituras == [11]


def test_l2_ficheiro_no_limite_e_aceite() -> None:
    servidor = Servidor({"/saida/RET_1.csv.pgp": b"x" * 10})
    cliente = SftpFalso(servidor)
    assert _adaptador(cliente, tamanho_max=10).descarregar("RET_1.csv.pgp") == b"x" * 10
    assert cliente.leituras == [11]
