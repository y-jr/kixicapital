"""Tipos de proposta e forma dos seus dados (RF-BKO-03, RF-BKO-07). Sem I/O.

Uma proposta guarda em `dados` só o necessário para a executar depois de aprovada. O nome de
um operador novo vai em `nome_operador` (a auditoria omite-o; o `nome` de um banco não é
pessoal e fica visível).
"""

from enum import StrEnum


class TipoProposta(StrEnum):
    CRIAR_OPERADOR = "criar_operador"
    DESATIVAR_OPERADOR = "desativar_operador"
    REATIVAR_OPERADOR = "reativar_operador"
    MUDAR_PAPEL_OPERADOR = "mudar_papel_operador"
    REPOR_ACESSO_OPERADOR = "repor_acesso_operador"
    CRIAR_BANCO = "criar_banco"
    ALTERAR_BANCO = "alterar_banco"


TIPOS_OPERADOR = frozenset(
    {
        TipoProposta.CRIAR_OPERADOR,
        TipoProposta.DESATIVAR_OPERADOR,
        TipoProposta.REATIVAR_OPERADOR,
        TipoProposta.MUDAR_PAPEL_OPERADOR,
        TipoProposta.REPOR_ACESSO_OPERADOR,
    }
)
TIPOS_BANCO = frozenset({TipoProposta.CRIAR_BANCO, TipoProposta.ALTERAR_BANCO})
TIPOS_CRIAR = frozenset({TipoProposta.CRIAR_OPERADOR, TipoProposta.CRIAR_BANCO})

# Papéis da Kixi (os valores de `kixi.core.security.Papel`; o domínio não importa FastAPI).
PAPEIS_KIXI = frozenset({"kixi_operador", "kixi_financeiro", "kixi_compliance"})
PAPEL_COMPLIANCE = "kixi_compliance"
PAPEL_OPERADOR = "kixi_operador"

# Campos de `dados` por tipo (todos obrigatórios; nenhum outro é aceite).
CAMPOS: dict[TipoProposta, frozenset[str]] = {
    TipoProposta.CRIAR_OPERADOR: frozenset({"nome_operador", "email", "papel", "banco_id"}),
    TipoProposta.DESATIVAR_OPERADOR: frozenset(),
    TipoProposta.REATIVAR_OPERADOR: frozenset(),
    TipoProposta.MUDAR_PAPEL_OPERADOR: frozenset({"papel"}),
    TipoProposta.REPOR_ACESSO_OPERADOR: frozenset(),
    TipoProposta.CRIAR_BANCO: frozenset(
        {"codigo", "nome", "dia_processamento_salarios", "custodia_flg", "ativo"}
    ),
    TipoProposta.ALTERAR_BANCO: frozenset(
        {"codigo", "nome", "dia_processamento_salarios", "custodia_flg", "ativo"}
    ),
}


def exige_compliance(tipo: TipoProposta, dados: dict[str, object], papel_alvo: str | None) -> bool:
    """Criar, promover ou reativar uma conta da Kixi aprova-o o Compliance, não outro Operador
    Kixi (revisão de segurança A2: dois operadores em conluio não criam identidades novas
    para aprovar sozinhos lotes ou parâmetros). `papel_alvo`: o papel atual do operador alvo.

    Repor o acesso fica de fora: o convite vai para o e-mail que a conta já tem."""
    if tipo in (TipoProposta.CRIAR_OPERADOR, TipoProposta.MUDAR_PAPEL_OPERADOR):
        return dados.get("papel") in PAPEIS_KIXI
    if tipo == TipoProposta.REATIVAR_OPERADOR:
        return papel_alvo in PAPEIS_KIXI
    return False


class DadosInvalidos(ValueError):
    pass


def verificar_campos(tipo: TipoProposta, dados: dict[str, object]) -> None:
    """Os campos de `dados` são exatamente os do tipo; os tipos de cada valor verificam-se
    no serviço do módulo dono (identidade ou onboarding)."""
    esperados = CAMPOS[tipo]
    if set(dados) != esperados:
        em_falta = sorted(esperados - set(dados))
        a_mais = sorted(set(dados) - esperados)
        partes = []
        if em_falta:
            partes.append(f"em falta: {', '.join(em_falta)}")
        if a_mais:
            partes.append(f"não aceites: {', '.join(a_mais)}")
        raise DadosInvalidos("; ".join(partes))
