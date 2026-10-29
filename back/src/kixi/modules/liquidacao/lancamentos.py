"""Transações do razão para um ciclo de kixikila (secção 10.3 dos requisitos)."""

from kixi.modules.liquidacao.domain import Liquidacao
from kixi.modules.razao.domain import CodigoConta, TipoConta, Transacao, credito, debito

FLG = CodigoConta(TipoConta.FLG_CUSTODIA)


def contribuicao_creditada(kixikila_id: str, participacao_id: str, ciclo: int,
                           valor: int) -> Transacao:
    return Transacao(
        tipo="contribuicao_creditada",
        referencia=f"{kixikila_id}/{ciclo}/{participacao_id}",
        chave_idempotencia=f"contrib:{kixikila_id}:{ciclo}:{participacao_id}",
        linhas=(
            debito(FLG, valor),
            credito(CodigoConta(TipoConta.KIXIKILA_EM_LIQUIDACAO, kixikila_id), valor),
        ),
    )


def liquidacao_do_ciclo(kixikila_id: str, ciclo: int, beneficiario_id: str,
                        liquidacao: Liquidacao) -> Transacao:
    linhas = [
        debito(CodigoConta(TipoConta.KIXIKILA_EM_LIQUIDACAO, kixikila_id), liquidacao.cabeca),
        credito(CodigoConta(TipoConta.A_PAGAR_PARTICIPANTE, beneficiario_id),
                liquidacao.liquido_beneficiario),
        credito(CodigoConta(TipoConta.RECEITA_COMISSOES), liquidacao.parte_kixi),
    ]
    linhas += [
        credito(CodigoConta(TipoConta.COMISSAO_A_PAGAR_BANCO, banco), valor)
        for banco, valor in sorted(liquidacao.parte_bancos.items())
        if valor > 0
    ]
    return Transacao(
        tipo="liquidacao_ciclo",
        referencia=f"{kixikila_id}/{ciclo}",
        chave_idempotencia=f"liq:{kixikila_id}:{ciclo}",
        linhas=tuple(linhas),
    )


def pagamento_confirmado(kixikila_id: str, ciclo: int, beneficiario_id: str,
                         valor: int) -> Transacao:
    return Transacao(
        tipo="pagamento_confirmado",
        referencia=f"{kixikila_id}/{ciclo}",
        chave_idempotencia=f"pag:{kixikila_id}:{ciclo}",
        linhas=(
            debito(CodigoConta(TipoConta.A_PAGAR_PARTICIPANTE, beneficiario_id), valor),
            credito(FLG, valor),
        ),
    )
