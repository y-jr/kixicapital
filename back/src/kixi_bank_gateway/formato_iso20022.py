"""Esqueleto do formato ISO 20022, o preferido na questão 2 da secção 16.

- pain.008 (débitos diretos) para os lotes `contribuicoes` e `receita`;
- pain.001 (transferências) para `pagamentos` e `comissoes`;
- camt.054 (aviso de débito/crédito) para o retorno;
- camt.053 (extrato de conta) para o extrato da conta FLG (contrato v1.1).

A `referencia` do contrato vai no `EndToEndId` (até 35 caracteres) e volta no camt.054.
O cabeçalho de controlo do CSV corresponde ao `GrpHdr` (`MsgId` = lote, `NbOfTxs`, `CtrlSum`):
a mesma regra de rejeitar o ficheiro inteiro se não baterem (RF-BAN-03).

TODO(ISO 20022): implementar quando o banco piloto confirmar as versões das mensagens
(pain.008.001.08? pain.001.001.09? camt.054.001.08?) e os campos obrigatórios. Usar um parser
XML seguro (`defusedxml`), validar contra o XSD oficial e só então registar em
`formato.FORMATOS`. Nada mais no gateway precisa de mudar.
"""

from __future__ import annotations

from .formato import Extrato, Lote, Retorno


class FormatoIso20022:
    identificador = "iso20022-v1"
    extensao = ".xml"

    def gerar_lote(self, lote: Lote) -> bytes:
        raise NotImplementedError("ISO 20022: pain.008 / pain.001 por implementar")

    def ler_retorno(self, conteudo: bytes, banco_esperado: str) -> Retorno:
        raise NotImplementedError("ISO 20022: camt.054 por implementar")

    def lote_do_retorno(self, conteudo: bytes) -> str | None:
        return None

    def e_extrato(self, conteudo: bytes) -> bool:
        return False

    def ler_extrato(self, conteudo: bytes, banco_esperado: str) -> Extrato:
        raise NotImplementedError("ISO 20022: camt.053 por implementar")
