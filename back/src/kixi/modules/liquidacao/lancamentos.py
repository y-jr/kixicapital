"""Transações do razão de um ciclo de kixikila (secção 10.3 dos requisitos).

Puro: só constrói as `Transacao`; quem as regista é `razao.service.registar`, que é
idempotente pela chave. As chaves são semânticas, para um job reexecutado ou um ficheiro
reimportado nunca lançarem duas vezes (RF-LIQ-06, TC-09):

- `contrib:<kixikila>:<ciclo>:<participação>`, uma por contribuição;
- `liq:<kixikila>:<ciclo>`, uma por ciclo (a liquidação lança-se uma só vez);
- `pag:<kixikila>:<ciclo>`, o pagamento confirmado pelo banco;
- `com:<instrução>` e `rec:<instrução>`, as saídas do FLG para os bancos e para a Kixi;
- `taxa_anual:<utilizador>:<ano>`, a taxa anual debitada (RF-FAT-01): uma por utilizador e
  ano, qualquer que seja a tentativa que o banco executou.

Os donos das contas são ids: kixikila, utilizador (o beneficiário) e banco.
"""

from collections.abc import Mapping

from kixi.modules.liquidacao.domain import Liquidacao
from kixi.modules.razao.domain import CodigoConta, Linha, TipoConta, Transacao, credito, debito

FLG = CodigoConta(TipoConta.FLG_CUSTODIA)
RECEITA = CodigoConta(TipoConta.RECEITA_COMISSOES)
RECEITA_TAXA = CodigoConta(TipoConta.RECEITA_TAXA_ANUAL)
IVA = CodigoConta(TipoConta.IVA_A_PAGAR)
OPERACIONAL = CodigoConta(TipoConta.OPERACIONAL_KIXI)


def em_liquidacao(kixikila_id: str) -> CodigoConta:
    return CodigoConta(TipoConta.KIXIKILA_EM_LIQUIDACAO, kixikila_id)


def a_pagar(utilizador_id: str) -> CodigoConta:
    return CodigoConta(TipoConta.A_PAGAR_PARTICIPANTE, utilizador_id)


def comissao_do_banco(banco_id: str) -> CodigoConta:
    return CodigoConta(TipoConta.COMISSAO_A_PAGAR_BANCO, banco_id)


def chave_liquidacao(kixikila_id: str, ciclo: int) -> str:
    return f"liq:{kixikila_id}:{ciclo}"


def contribuicao_creditada(
    kixikila_id: str, participacao_id: str, ciclo: int, valor: int
) -> Transacao:
    return Transacao(
        tipo="contribuicao_creditada",
        referencia=f"{kixikila_id}/{ciclo}/{participacao_id}",
        chave_idempotencia=f"contrib:{kixikila_id}:{ciclo}:{participacao_id}",
        linhas=(debito(FLG, valor), credito(em_liquidacao(kixikila_id), valor)),
    )


def liquidacao_do_ciclo(
    kixikila_id: str,
    ciclo: int,
    beneficiario_id: str,
    liquidacao: Liquidacao,
    bancos: Mapping[str, str] | None = None,
) -> Transacao:
    """D0: a cabeça sai de "Kixikila em liquidação" para o beneficiário, a receita, o IVA e
    a comissão de cada banco. `bancos` traduz o código do banco (chave de `parte_bancos`)
    para o dono da conta (o id do banco); sem ele, o dono é o próprio código."""
    bancos = bancos or {}
    linhas: list[Linha] = [
        debito(em_liquidacao(kixikila_id), liquidacao.cabeca),
        credito(a_pagar(beneficiario_id), liquidacao.liquido_beneficiario),
    ]
    if liquidacao.receita_kixi > 0:
        linhas.append(credito(RECEITA, liquidacao.receita_kixi))
    if liquidacao.iva > 0:
        linhas.append(credito(IVA, liquidacao.iva))
    linhas += [
        credito(comissao_do_banco(bancos.get(banco, banco)), valor)
        for banco, valor in sorted(liquidacao.parte_bancos.items())
        if valor > 0
    ]
    return Transacao(
        tipo="liquidacao_ciclo",
        referencia=f"{kixikila_id}/{ciclo}",
        chave_idempotencia=chave_liquidacao(kixikila_id, ciclo),
        linhas=tuple(linhas),
    )


def pagamento_confirmado(
    kixikila_id: str, ciclo: int, beneficiario_id: str, valor: int
) -> Transacao:
    return Transacao(
        tipo="pagamento_confirmado",
        referencia=f"{kixikila_id}/{ciclo}",
        chave_idempotencia=f"pag:{kixikila_id}:{ciclo}",
        linhas=(debito(a_pagar(beneficiario_id), valor), credito(FLG, valor)),
    )


def comissao_paga(banco_id: str, instrucao: str, valor: int) -> Transacao:
    """Repartição mensal confirmada (RF-LIQ-07): o passivo para com o banco sai do FLG."""
    return Transacao(
        tipo="comissao_paga",
        referencia=instrucao,
        chave_idempotencia=f"com:{instrucao}",
        linhas=(debito(comissao_do_banco(banco_id), valor), credito(FLG, valor)),
    )


def receita_transferida(instrucao: str, valor: int) -> Transacao:
    """A parte Kixi (com o IVA) passa do FLG para a conta operacional. O IVA continua em
    "IVA a pagar" até ser entregue à AGT, fora da plataforma."""
    return Transacao(
        tipo="receita_transferida",
        referencia=instrucao,
        chave_idempotencia=f"rec:{instrucao}",
        linhas=(debito(OPERACIONAL, valor), credito(FLG, valor)),
    )


def chave_taxa_anual(utilizador_id: str, ano: int) -> str:
    return f"taxa_anual:{utilizador_id}:{ano}"


def taxa_anual_cobrada(utilizador_id: str, ano: int, valor: int, iva: int) -> Transacao:
    """RF-FAT-01, regra 6.6: o débito da taxa chegou ao FLG. D FLG (valor) / C Receita taxa
    anual (valor − IVA) / C IVA a pagar (IVA). Ex.: 1.000 Kz → 877,19 + 122,81. A receita e o
    IVA saem do FLG na repartição mensal, com a receita das comissões."""
    if not 0 <= iva < valor:
        raise ValueError("IVA da taxa incoerente")
    linhas = [debito(FLG, valor), credito(RECEITA_TAXA, valor - iva)]
    if iva > 0:
        linhas.append(credito(IVA, iva))
    return Transacao(
        tipo="taxa_anual_cobrada",
        referencia=f"{utilizador_id}/{ano}",
        chave_idempotencia=chave_taxa_anual(utilizador_id, ano),
        linhas=tuple(linhas),
    )
