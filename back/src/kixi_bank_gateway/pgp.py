"""Assinatura e cifragem PGP dos ficheiros (RF-BAN-01, TC-10), com `python-gnupg`.

- Envio: assinado com a chave própria e cifrado para a chave do destinatário E para a própria,
  para que o arquivo de 10 anos (RF-BAN-04) continue legível pela Kixi.
- Receção: decifra e exige pelo menos uma assinatura, todas válidas e todas da chave do
  remetente, identificada pela fingerprint fixada na configuração. Qualquer outra coisa (sem
  assinatura, outra chave, ficheiro adulterado, não cifrado) rejeita o ficheiro inteiro.

O `GNUPGHOME` é próprio do gateway (uma pasta temporária, por omissão): as chaves entram a
partir da configuração em cada arranque e nada depende do porta-chaves do sistema.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Protocol

import gnupg

from .formato import CodigoErro, FicheiroInvalido


class ErroPgp(RuntimeError):
    """Falha de configuração ou de operação local (chave em falta, gpg indisponível)."""


class Pgp(Protocol):
    def assinar_e_cifrar(self, conteudo: bytes, destinatario: str) -> bytes: ...

    def decifrar_e_verificar(self, conteudo: bytes, assinante: str) -> bytes: ...


def ambiente_gpg(home: str, binario: str) -> dict[str, str]:
    """Ambiente mínimo para o processo gpg: sem os segredos GATEWAY_* / SIMULADOR_*.

    Em Windows (só dev), o gpg do Git é um programa MSYS que não percebe `C:\\...` em
    `--homedir`: passa-se `GNUPGHOME=/c/...` no ambiente.
    """
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("GATEWAY_", "SIMULADOR_", "KIXI_"))
    }
    caminho = Path(home).resolve()
    resolvido = shutil.which(binario) or binario
    if os.name == "nt" and f"{os.sep}usr{os.sep}bin{os.sep}" in resolvido.lower():
        unidade = caminho.drive.rstrip(":").lower()
        env["GNUPGHOME"] = f"/{unidade}{caminho.as_posix()[len(caminho.drive) :]}"
    else:
        env["GNUPGHOME"] = str(caminho)
    return env


# Teto do conteúdo em claro: uma mensagem OpenPGP comprimida de poucos MiB pode expandir-se para
# GB antes de a assinatura ser verificada (revisão ISO 20022, M2). O gpg pára em `--max-output`.
TAMANHO_MAX_CLARO = 64 * 1024 * 1024  # a confirmar com o volume do banco piloto


class CofrePgp:
    """Um porta-chaves com a chave própria (privada) e as chaves públicas dos parceiros."""

    def __init__(
        self,
        proprio: str,
        senha: str | None = None,
        *,
        gnupghome: str | None = None,
        binario: str = "gpg",
        max_claro: int = TAMANHO_MAX_CLARO,
    ) -> None:
        self.proprio = proprio.replace(" ", "").upper()
        self.max_claro = max_claro
        self._senha = senha
        self._temporaria = gnupghome is None
        self.home = gnupghome or tempfile.mkdtemp(prefix="kixi-gnupg-")
        Path(self.home).mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            Path(self.home).chmod(0o700)
        try:
            self._gpg = gnupg.GPG(gpgbinary=binario, env=ambiente_gpg(self.home, binario))
        except (OSError, ValueError) as exc:
            raise ErroPgp("gpg indisponível") from exc
        self._gpg.encoding = "utf-8"

    def __repr__(self) -> str:
        return f"CofrePgp(proprio={self.proprio!r})"

    # --- chaves ------------------------------------------------------------------------------

    def importar(self, armored: str, fingerprint: str, *, senha: str | None = None) -> None:
        """Importa uma chave e confirma que é exatamente a da fingerprint fixada."""
        esperada = fingerprint.replace(" ", "").upper()
        resultado = self._gpg.import_keys(armored, passphrase=senha)
        importadas = {fp.upper() for fp in resultado.fingerprints if fp}
        if importadas != {esperada}:  # o cofre é descartado: o gateway não arranca
            raise ErroPgp("a chave importada não corresponde à fingerprint configurada")

    def importar_propria(self, armored: str) -> None:
        self.importar(armored, self.proprio, senha=self._senha)
        if not any(
            k["fingerprint"].upper() == self.proprio for k in self._gpg.list_keys(secret=True)
        ):
            raise ErroPgp("a chave própria tem de incluir a parte privada")

    # --- operações ---------------------------------------------------------------------------

    def assinar_e_cifrar(self, conteudo: bytes, destinatario: str) -> bytes:
        resultado = self._gpg.encrypt(
            conteudo,
            [destinatario.replace(" ", "").upper(), self.proprio],
            sign=self.proprio,
            passphrase=self._senha,
            armor=False,
            always_trust=True,  # a confiança vem da fingerprint fixada, não da rede de confiança
        )
        if not resultado.ok or not resultado.data:
            raise ErroPgp("assinatura ou cifragem falhou")
        return bytes(resultado.data)

    def decifrar_e_verificar(self, conteudo: bytes, assinante: str) -> bytes:
        esperado = assinante.replace(" ", "").upper()
        resultado = self._gpg.decrypt(
            conteudo, passphrase=self._senha, extra_args=["--max-output", str(self.max_claro)]
        )
        if not resultado.ok:
            raise FicheiroInvalido(CodigoErro.DECIFRAGEM_FALHOU)
        assinaturas = list(getattr(resultado, "sig_info", {}).values())
        if not resultado.valid or (resultado.pubkey_fingerprint or "").upper() != esperado:
            raise FicheiroInvalido(CodigoErro.ASSINATURA_INVALIDA)
        if any(
            (s.get("pubkey_fingerprint") or "").upper() != esperado
            or s.get("status") != "signature valid"
            for s in assinaturas
        ):
            raise FicheiroInvalido(CodigoErro.ASSINATURA_INVALIDA)
        return bytes(resultado.data)

    def fechar(self) -> None:
        """Remove a pasta temporária (o gpg-agent dessa pasta termina quando ela desaparece)."""
        if self._temporaria:
            shutil.rmtree(self.home, ignore_errors=True)
