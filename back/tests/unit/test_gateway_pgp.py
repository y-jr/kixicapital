"""PGP: assinatura válida, assinatura de outra chave e ficheiro adulterado (TC-10, RF-BAN-01).

As chaves são geradas no momento (gateway_apoio), nunca guardadas no repositório.
"""

from collections.abc import Iterator

import gnupg
import pytest

from gateway_apoio import chaves, novo_cofre
from kixi_bank_gateway.formato import CodigoErro, FicheiroInvalido
from kixi_bank_gateway.pgp import CofrePgp, ErroPgp, ambiente_gpg

CLARO = b"#KIXI;versao=1;banco=BAI\nreferencia;estado;valor;motivo\n"


@pytest.fixture(scope="module")
def kixi() -> Iterator[CofrePgp]:
    c = chaves()
    cofre = novo_cofre(c.kixi, c.banco)
    yield cofre
    cofre.fechar()


@pytest.fixture(scope="module")
def banco() -> Iterator[CofrePgp]:
    c = chaves()
    cofre = novo_cofre(c.banco, c.kixi)
    yield cofre
    cofre.fechar()


def _rejeita(cofre: CofrePgp, conteudo: bytes, assinante: str, codigo: CodigoErro) -> None:
    with pytest.raises(FicheiroInvalido) as exc:
        cofre.decifrar_e_verificar(conteudo, assinante)
    assert exc.value.codigo is codigo


def test_assinatura_valida_do_banco(kixi: CofrePgp, banco: CofrePgp) -> None:
    cifrado = banco.assinar_e_cifrar(CLARO, chaves().kixi.fingerprint)
    assert CLARO not in cifrado
    assert kixi.decifrar_e_verificar(cifrado, chaves().banco.fingerprint) == CLARO


def test_envio_cifrado_tambem_para_a_kixi(kixi: CofrePgp, banco: CofrePgp) -> None:
    """O arquivo de 10 anos tem de continuar legível pela Kixi (RF-BAN-04)."""
    cifrado = kixi.assinar_e_cifrar(CLARO, chaves().banco.fingerprint)
    assert banco.decifrar_e_verificar(cifrado, chaves().kixi.fingerprint) == CLARO
    assert kixi.decifrar_e_verificar(cifrado, chaves().kixi.fingerprint) == CLARO


def test_tc10_assinatura_de_outra_chave_conhecida(kixi: CofrePgp, banco: CofrePgp) -> None:
    """A Kixi assina para si própria: assinatura válida, mas não é a do banco."""
    cifrado = kixi.assinar_e_cifrar(CLARO, chaves().banco.fingerprint)
    _rejeita(kixi, cifrado, chaves().banco.fingerprint, CodigoErro.ASSINATURA_INVALIDA)


def test_tc10_assinatura_de_chave_desconhecida(kixi: CofrePgp) -> None:
    c = chaves()
    intruso = novo_cofre(c.intruso, c.kixi)
    try:
        cifrado = intruso.assinar_e_cifrar(CLARO, c.kixi.fingerprint)
    finally:
        intruso.fechar()
    _rejeita(kixi, cifrado, c.banco.fingerprint, CodigoErro.ASSINATURA_INVALIDA)


def test_tc10_assinatura_de_chave_intrusa_no_porta_chaves() -> None:
    """Mesmo que a chave intrusa esteja importada, só vale a fingerprint fixada do banco."""
    c = chaves()
    kixi = novo_cofre(c.kixi, c.banco, c.intruso)
    intruso = novo_cofre(c.intruso, c.kixi)
    try:
        cifrado = intruso.assinar_e_cifrar(CLARO, c.kixi.fingerprint)
        _rejeita(kixi, cifrado, c.banco.fingerprint, CodigoErro.ASSINATURA_INVALIDA)
    finally:
        intruso.fechar()
        kixi.fechar()


def test_tc10_ficheiro_adulterado(kixi: CofrePgp, banco: CofrePgp) -> None:
    cifrado = bytearray(banco.assinar_e_cifrar(CLARO, chaves().kixi.fingerprint))
    cifrado[len(cifrado) // 2] ^= 0x01
    with pytest.raises(FicheiroInvalido) as exc:
        kixi.decifrar_e_verificar(bytes(cifrado), chaves().banco.fingerprint)
    assert exc.value.codigo in (CodigoErro.DECIFRAGEM_FALHOU, CodigoErro.ASSINATURA_INVALIDA)


def test_tc10_ficheiro_em_claro(kixi: CofrePgp) -> None:
    _rejeita(kixi, CLARO, chaves().banco.fingerprint, CodigoErro.DECIFRAGEM_FALHOU)


def test_tc10_cifrado_sem_assinatura(kixi: CofrePgp) -> None:
    c = chaves()
    gpg = gnupg.GPG(env=ambiente_gpg(kixi.home, "gpg"))
    cifrado = gpg.encrypt(CLARO, [c.kixi.fingerprint], armor=False, always_trust=True)
    assert cifrado.ok
    _rejeita(kixi, bytes(cifrado.data), c.banco.fingerprint, CodigoErro.ASSINATURA_INVALIDA)


def test_tc10_assinado_sem_cifrar(kixi: CofrePgp, banco: CofrePgp) -> None:
    c = chaves()
    gpg = gnupg.GPG(env=ambiente_gpg(banco.home, "gpg"))
    assinado = gpg.sign(CLARO, keyid=c.banco.fingerprint, passphrase=c.banco.senha, binary=True)
    _rejeita(kixi, bytes(assinado.data), c.banco.fingerprint, CodigoErro.DECIFRAGEM_FALHOU)


def test_importar_recusa_chave_que_nao_e_a_da_fingerprint() -> None:
    c = chaves()
    cofre = CofrePgp(c.kixi.fingerprint, c.kixi.senha)
    try:
        with pytest.raises(ErroPgp):
            cofre.importar(c.intruso.publica, c.banco.fingerprint)
        with pytest.raises(ErroPgp):
            cofre.importar(c.banco.publica + c.intruso.publica, c.banco.fingerprint)
    finally:
        cofre.fechar()


def test_chave_propria_tem_de_ser_privada() -> None:
    c = chaves()
    cofre = CofrePgp(c.kixi.fingerprint, c.kixi.senha)
    try:
        with pytest.raises(ErroPgp):
            cofre.importar_propria(c.kixi.publica)
    finally:
        cofre.fechar()


def test_repr_sem_segredos() -> None:
    c = chaves()
    cofre = CofrePgp(c.kixi.fingerprint, c.kixi.senha)
    try:
        assert c.kixi.senha not in repr(cofre)
    finally:
        cofre.fechar()


def test_m2_conteudo_descomprimido_acima_do_teto_e_recusado(banco: CofrePgp) -> None:
    """Uma mensagem comprimida pequena que se expande para lá do teto não chega a ser lida."""
    c = chaves()
    pequena = novo_cofre(c.kixi, c.banco)
    pequena.max_claro = 64 * 1024
    try:
        cifrado = banco.assinar_e_cifrar(b"0" * (1024 * 1024), c.kixi.fingerprint)
        assert len(cifrado) < 64 * 1024  # comprimido
        with pytest.raises(FicheiroInvalido) as exc:  # o gpg pára: a assinatura fica por ver
            pequena.decifrar_e_verificar(cifrado, c.banco.fingerprint)
        assert exc.value.codigo in (CodigoErro.DECIFRAGEM_FALHOU, CodigoErro.ASSINATURA_INVALIDA)
        assert (
            pequena.decifrar_e_verificar(
                banco.assinar_e_cifrar(CLARO, c.kixi.fingerprint), c.banco.fingerprint
            )
            == CLARO
        )
    finally:
        pequena.fechar()
