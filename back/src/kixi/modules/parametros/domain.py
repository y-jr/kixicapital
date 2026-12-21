"""Parâmetros financeiros versionados (RF-BKO-03).

Os valores por omissão vêm do inquérito "Respostas Financeiras Para Desenvolvimento".
Em produção são lidos da tabela `parametro`; uma kixikila usa sempre a versão em vigor
na sua ativação. Os itens marcados "a confirmar" estão na secção 16 dos requisitos.
"""

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from kixi.core.money import Centimos, formatar_kz, kz


class NivelMercado(StrEnum):
    PRIMARIO = "primario"
    SECUNDARIO = "secundario"
    TERCIARIO = "terciario"


@dataclass(frozen=True, slots=True)
class ParametrosFinanceiros:
    versao: int = 1
    comissao_sobre_cabeca: Decimal = Decimal("0.01")  # 1% de cada cabeça
    parte_kixi_da_comissao: Decimal = Decimal("0.70")  # 70% Kixi, 30% bancos
    max_participantes: int = 6
    min_participantes: int = 2
    # Questão 5: 1.000 Kz por utilizador e por ano, IVA incluído (regra 6.6).
    taxa_anual: Centimos = field(default_factory=lambda: kz(1000))
    prazo_resposta_banco_dias_uteis: int = 2
    dias_antes_instrucao: int = 5  # D-5
    candidaturas_por_hora: int = 20  # candidaturas + desistências por pessoa (RNF-09); a confirmar
    # Limite L por nível (regra 6.3, questão 6 da secção 16; a validar com o banco piloto).
    # Aplica-se o mais restritivo entre o nível da nova kixikila e os níveis das
    # participações ativas ou reservadas do utilizador: min(L).
    limite_por_nivel: dict[NivelMercado, Decimal] = field(
        default_factory=lambda: {
            NivelMercado.TERCIARIO: Decimal("0.30"),
            NivelMercado.SECUNDARIO: Decimal("0.40"),
            NivelMercado.PRIMARIO: Decimal("0.50"),
        }
    )
    # Faixas da contribuição mensal por nível, em cêntimos, com os dois extremos incluídos
    # (regra 6.3, questão 6; proposta inicial a validar com o banco piloto).
    faixas_contribuicao: dict[NivelMercado, tuple[Centimos, Centimos]] = field(
        default_factory=lambda: {
            NivelMercado.TERCIARIO: (kz(10_000), kz(100_000)),
            NivelMercado.SECUNDARIO: (kz(100_001), kz(500_000)),
            NivelMercado.PRIMARIO: (kz(500_001), kz(2_000_000)),
        }
    )
    # Salário mínimo validado para entrar em cada nível (regra 6.3). Sem valores: a confirmar.
    salario_minimo_por_nivel: dict[NivelMercado, Centimos] = field(default_factory=dict)
    # IVA de 14% incluído no 1% (regras 6.1 e 6.6, questão 10): IVA = round(K × 14/114).
    iva_taxa: Decimal = Decimal("0.14")
    # A confirmar com o fiscalista: o IVA sobre os 0,3% dos bancos. Hoje fica fora (False).
    iva_sobre_parte_bancos: bool = False
    # D0 = D-salário do banco criador + 2 dias úteis (regra 6.2, questão 4). A confirmar com
    # o banco piloto (dia de salários).
    dias_uteis_apos_salario: int = 2


PARAMETROS_PADRAO = ParametrosFinanceiros()


@dataclass(frozen=True, slots=True)
class ParametrosTaxaAnual:
    """Taxa anual (RF-FAT-01, regra 6.6, questão 5). O valor e o IVA são os de
    `ParametrosFinanceiros` (`taxa_anual`, `iva_taxa`) em vigor na data da cobrança; aqui fica
    a política, quase toda a confirmar com a equipa Kixi."""

    versao: int = 1
    # A primeira cobrança é no 1.º aniversário da primeira ativação (False). A alternativa,
    # cobrar logo no ano da ativação, é True. A confirmar.
    cobrar_no_ano_da_ativacao: bool = False
    # Débitos recusados pelo banco até a taxa ficar `em_atraso` (depois, só a cobrança
    # manual: TODO). A confirmar.
    max_tentativas: int = 3
    # M2 (revisão S5): o valor que cada versão do texto do mandato (ecrã 14) autoriza a
    # debitar como taxa anual, em cêntimos com o IVA. Uma versão fora do mapa (ex.: a 1.1)
    # não autoriza nenhum débito. Mudar a `taxa_anual` exige uma versão nova do texto com o
    # valor novo (`verificar_taxa_e_mandato`, no arranque). A confirmar com o jurista.
    taxa_autorizada_por_versao: dict[str, Centimos] = field(
        default_factory=lambda: {"1.2": kz(1000)}
    )

    @property
    def versoes_mandato_com_taxa(self) -> frozenset[str]:
        return frozenset(self.taxa_autorizada_por_versao)

    def autoriza(self, versao_mandato: str | None, valor: int) -> bool:
        """O mandato desta versão autoriza debitar exatamente este valor de taxa."""
        return versao_mandato is not None and (
            self.taxa_autorizada_por_versao.get(versao_mandato) == valor
        )


PARAMETROS_TAXA_ANUAL_PADRAO = ParametrosTaxaAnual()


@dataclass(frozen=True, slots=True)
class ParametrosAutenticacao:
    """Conta e autenticação (RF-AUT-01 a 05, RNF-06, RNF-08, RNF-09).

    Os requisitos não fixam quase nenhum destes valores: os marcados "a confirmar" são
    propostas a validar com a equipa Kixi.
    """

    versao: int = 1
    idade_minima: int = 18  # a confirmar (maioridade; não está nos requisitos)
    # RNF-06 / ASVS L2 V2.1.1 pede 12; o mockup 05 diz "Mínimo 8 caracteres". A confirmar.
    palavra_passe_min: int = 12
    palavra_passe_max: int = 128
    otp_digitos: int = 6  # mockup 03
    otp_validade_segundos: int = 300  # a confirmar
    otp_max_tentativas: int = 5  # por código; a confirmar
    otp_reenvio_segundos: int = 60  # mockup 03 mostra contagem decrescente; a confirmar
    otp_max_envios_por_hora: int = 5  # TC-18: acima disto, 429; a confirmar
    # Códigos errados por pessoa em 24 h, somando todas as finalidades e reenvios. Acima
    # disto, nenhum código é aceite até passar o prazo (contra força bruta). A confirmar.
    otp_max_falhas_por_dia: int = 10
    conta_pendente_expira_segundos: int = 24 * 3600  # registo nunca verificado; a confirmar
    # Job de limpeza dos registos pendentes expirados (RNF-13): no máximo isto por execução.
    limpeza_pendentes_por_execucao: int = 500
    # Sessões (RNF-08): o refresh dura 7 dias desde o login, sem renovar o prazo a cada
    # rotação. Operadores: 12 h (ASVS L2 V3.3.2). A confirmar.
    sessao_operador_segundos: int = 12 * 3600
    email_ligacao_validade_segundos: int = 24 * 3600  # a confirmar
    # Convite dos operadores (RF-BKO-07): validade da ligação e códigos TOTP errados antes de
    # o convite ser anulado (é preciso pedir outro). A confirmar.
    convite_validade_segundos: int = 24 * 3600
    convite_max_tentativas: int = 5
    # RF-AUT-05, TC-18, RNF-09 (revisão S0 passo 3, S6): as falhas contam-se por (conta, IP).
    # À 5.ª falha do mesmo IP em 15 min, esse par fica bloqueado 15 min; os outros IPs não
    # (quem sabe o e-mail de alguém não lhe bloqueia a conta). Contra ataques distribuídos
    # por muitos IPs, há um teto por conta, mais alto, que bloqueia a conta para todos.
    login_max_tentativas: int = 5  # por (conta, IP)
    login_bloqueio_segundos: int = 15 * 60  # mockup 03 ("15 minutos"); a confirmar
    # Teto por conta: falhas de qualquer IP em `login_janela_conta_segundos`. A confirmar.
    login_max_falhas_conta: int = 20
    login_janela_conta_segundos: int = 15 * 60  # a confirmar
    # Atraso progressivo leve depois de cada falha do mesmo par (conta, IP): a partir da 2.ª,
    # base × 2^(n−2), até ao teto. Com 5 tentativas: 0; 0,25; 0,5; 1 s; depois bloqueia.
    login_atraso_base_ms: int = 250  # a confirmar
    login_atraso_max_ms: int = 2000  # a confirmar
    # Limites e bloqueios por IP (M1, revisão S6): um IPv6 conta pelo prefixo (o cliente tem
    # normalmente um /64 inteiro); um IPv4 pelo endereço. A confirmar.
    ip_prefixo_v6: int = 64
    login_max_pedidos_por_minuto_ip: int = 20  # RNF-09; a confirmar
    registo_max_pedidos_por_hora_ip: int = 10  # RNF-09; a confirmar


PARAMETROS_AUTENTICACAO_PADRAO = ParametrosAutenticacao()


# Feriados nacionais fixos de Angola (dia, mês). A confirmar com a lista oficial em vigor e
# acrescentar os móveis (Carnaval, Sexta-feira Santa) e as pontes decretadas em cada ano.
FERIADOS_FIXOS_ANGOLA: tuple[tuple[int, int], ...] = (
    (1, 1),  # Ano Novo
    (4, 2),  # Início da Luta Armada
    (8, 3),  # Dia Internacional da Mulher
    (4, 4),  # Dia da Paz
    (1, 5),  # Dia do Trabalhador
    (17, 9),  # Dia do Fundador da Nação e do Herói Nacional
    (2, 11),  # Dia dos Finados
    (11, 11),  # Dia da Independência
    (25, 12),  # Dia de Natal
)


def feriados(anos: range) -> frozenset[date]:
    return frozenset(date(ano, mes, dia) for ano in anos for dia, mes in FERIADOS_FIXOS_ANGOLA)


@dataclass(frozen=True, slots=True)
class ParametrosValidacao:
    """Validação bancária do participante (RF-ONB-02 a 04)."""

    versao: int = 1
    # Mockup 06 ("normalmente em até 2 dias úteis") e métrica da secção 13.2. A confirmar:
    # o que acontece quando o prazo passa (hoje só fica assinalado na fila do banco).
    prazo_decisao_dias_uteis: int = 2
    validade_meses: int = 12  # RF-ONB-04
    # Teto do salário mensal líquido validado: protege contra enganos (ex.: Kz em vez de
    # cêntimos) e valores absurdos. 100.000.000 Kz; a confirmar.
    salario_maximo_centimos: int = 100_000_000 * 100
    consultas_dados_completos_por_hora: int = 60  # B04, por operador; a confirmar


PARAMETROS_VALIDACAO_PADRAO = ParametrosValidacao()


@dataclass(frozen=True, slots=True)
class ParametrosOrdem:
    """Decisão do banco, ordem de recebimento e mandato (RF-CAN-04, 05, 07, RF-ORD)."""

    versao: int = 1
    # Motivos do B06. Os requisitos só pedem "com motivo"; a lista é a do mockup. A confirmar.
    motivos_rejeicao: tuple[str, ...] = (
        "capacidade_insuficiente",
        "situacao_de_credito",
        "dados_inconsistentes",
        "outro",
    )
    mensagem_max: int = 500  # "Mensagem para o cliente" (B06); a confirmar
    # Versão do texto do mandato (ecrã 14) gravada com a aceitação e o SHA-256 do texto,
    # como os Termos (RF-AUT-06). Muda quando o texto mudar. A confirmar com o jurídico.
    # 1.1 (S4): o D0 passou a ser o D-salário do banco criador + 2 dias úteis (regra 6.2),
    # por isso o período deixou de ser "dia N" de cada mês.
    # 1.2 (S5): cláusula do débito anual da taxa (RF-FAT-01, regra 6.6). A confirmar com o
    # jurista.
    versao_texto_mandato: str = "1.2"
    texto_mandato: str = (
        "Autorizo o {banco} a debitar da conta {conta} {valor} por mês, em {debitos} "
        "débitos ({periodo}; quando o dia calha num fim de semana ou feriado, passa para o "
        "dia útil seguinte), para a kixikila {referencia}. Aceito o calendário e a posição "
        "{posicao}, em que recebo {recebes}. Se uma contribuição falhar, o pagamento do "
        "grupo nesse mês é suspenso. Autorizo também o {banco} a debitar desta conta, uma vez "
        "por ano, a taxa anual da Kixi Capital, de "
        f"{formatar_kz(PARAMETROS_TAXA_ANUAL_PADRAO.taxa_autorizada_por_versao['1.2'])} "
        "com IVA incluído, no aniversário da minha primeira kixikila ativada, enquanto tiver "
        "uma kixikila ativa."
    )
    # Depois do sorteio, os participantes têm este prazo para assinar o mandato; passado o
    # prazo, o operador pode cancelar a kixikila. A confirmar.
    prazo_mandato_dias_uteis: int = 5
    decisoes_por_minuto: int = 60  # por operador do banco (RNF-09); a confirmar
    mandatos_por_hora: int = 10  # pedidos de código e assinaturas por pessoa; a confirmar


PARAMETROS_ORDEM_PADRAO = ParametrosOrdem()


@dataclass(frozen=True, slots=True)
class ParametrosLiquidacao:
    """CLKC: lotes, reconciliação e exceções (RF-LIQ, secção 12, regra 6.5)."""

    versao: int = 1
    # Secção 12: só os lotes de pagamento, comissões, receita (e taxas, S5) precisam da
    # aprovação do Financeiro. Os de cobrança (D−5) saem sem aprovação. A confirmar.
    cobranca_sem_aprovacao: bool = True
    # Limites de pedidos (RNF-09) por operador; a confirmar.
    aprovacoes_por_minuto: int = 20
    incumprimentos_por_minuto: int = 30
    excecoes_por_minuto: int = 60
    # Comprimento máximo das notas de escalada e resolução das exceções (O07); a confirmar.
    nota_max: int = 500
    # Ciclos que contam para "falhas nos últimos 6 ciclos" (B07).
    ciclos_no_kpi_de_falhas: int = 6
    # Lotes aprovados há mais do que isto e ainda não enviados voltam à fila (o gateway é
    # idempotente pelo lote_id). A confirmar.
    reenvio_lote_minutos: int = 10
    # M2 (revisão S4): acima destes totais, um lote de cobrança fica por aprovar em vez de
    # sair sozinho. Cêntimos. A confirmar com a equipa Kixi e o banco piloto.
    cobranca_max_por_lote: int = 500_000_000 * 100  # 500.000.000 Kz
    cobranca_max_diaria_por_banco: int = 2_000_000_000 * 100  # 2.000.000.000 Kz
    # A2: a idade máxima do extrato para aprovar e se o banco envia extratos intradiários
    # estão por confirmar; hoje basta um extrato com data ≥ à data-valor do lote.


PARAMETROS_LIQUIDACAO_PADRAO = ParametrosLiquidacao()


@dataclass(frozen=True, slots=True)
class ParametrosNotificacoes:
    """Notificações (RF-NOT-01 a 03, Lei 22/11). Os requisitos não fixam estes valores: são
    propostas a confirmar com a equipa Kixi (e a retenção com o DPO)."""

    versao: int = 1
    # Outbox: no máximo 5 tentativas, com espera exponencial (base × 2^(n−1), até ao teto);
    # depois, `falhou`.
    max_tentativas: int = 5
    espera_base_segundos: int = 60
    espera_max_segundos: int = 3600
    envios_por_execucao: int = 200  # notificações tratadas por execução do worker
    # Silêncio noturno (Africa/Luanda): sem SMS das 21h às 8h, exceto segurança e OTP; os
    # que caem nesse intervalo ficam para as 8h. A confirmar.
    silencio_inicio_hora: int = 21
    silencio_fim_hora: int = 8
    # Aviso prévio do débito: dias de calendário antes do D−5 (ecrã 13). A confirmar.
    aviso_debito_dias: int = 3
    # Retenção (Lei 22/11): as notificações apagam-se ao fim de 12 meses. A confirmar com o
    # DPO (apagar ou anonimizar; a auditoria guarda só ids e o modelo).
    retencao_meses: int = 12
    # Caixa (ecrã 15) e dispositivos de push.
    caixa_por_pagina: int = 30
    dispositivos_max: int = 10  # por participante; a confirmar
    dispositivos_por_hora: int = 20  # registos de token por pessoa (RNF-09); a confirmar


PARAMETROS_NOTIFICACOES_PADRAO = ParametrosNotificacoes()


@dataclass(frozen=True, slots=True)
class ParametrosRelatorios:
    """Relatórios do backoffice (RF-BKO-05). Propostas a confirmar com a equipa Kixi."""

    versao: int = 1
    meses_por_omissao: int = 6  # sem `de`: o mês atual e os 5 anteriores (como o O01)
    meses_max: int = 24  # intervalo máximo de um pedido
    pedidos_por_minuto: int = 30  # por operador (RNF-09)
    # B3 (revisão S6): datas aceites nos filtros. O piloto começa depois de 2024; o futuro
    # serve para ver os ciclos agendados. A confirmar.
    data_minima: date = date(2024, 1, 1)
    anos_futuro_max: int = 1
    # Exceções por idade (dias desde a abertura): limites superiores de cada faixa; a
    # última faixa é "mais de N dias".
    faixas_idade_excecoes_dias: tuple[int, ...] = (1, 7, 30)


PARAMETROS_RELATORIOS_PADRAO = ParametrosRelatorios()


@dataclass(frozen=True, slots=True)
class ParametrosAuditoria:
    """Partição e selagem da auditoria (RNF-12; pendentes da revisão de segurança do S0)."""

    versao: int = 1
    # RNF-12: 10 anos. Desanexar as partições mais antigas é decisão operacional (nunca
    # DELETE); o job só as lista.
    retencao_anos: int = 10
    # Partições mensais garantidas à frente do mês atual (a DEFAULT só apanha o imprevisto).
    meses_particoes_futuras: int = 3
    # Selagem por hash encadeado (HMAC): só se selam linhas com mais desta idade e anteriores
    # à transação mais antiga ainda aberta (que pode ainda inserir ids mais baixos). Cobre as
    # sessões de outros papéis, que o kixi_app não vê no pg_stat_activity. A confirmar.
    margem_selagem_segundos: int = 120
    linhas_por_bloco: int = 10_000
    blocos_por_execucao: int = 50  # 500.000 linhas por execução, no máximo
    # Consulta no backoffice (O09, RF-BKO-06). Propostas a confirmar com a equipa Kixi.
    consulta_dias_por_omissao: int = 7  # mockup O09: "Últimos 7 dias"
    consulta_dias_max: int = 92  # intervalo máximo de um pedido (poucas partições mensais)
    consulta_por_pagina: int = 50
    consulta_max_por_pagina: int = 200
    consultas_por_minuto: int = 30  # por operador (RNF-09)


PARAMETROS_AUDITORIA_PADRAO = ParametrosAuditoria()


def verificar_taxa_e_mandato(
    financeiros: ParametrosFinanceiros,
    ordem: ParametrosOrdem,
    taxa: ParametrosTaxaAnual,
) -> list[str]:
    """M2 (revisão S5): a taxa anual em vigor tem de ser a que a versão atual do texto do
    mandato autoriza, e esse texto tem de dizer o valor. Senão, os mandatos novos
    autorizariam um valor e a CLKC debitaria outro. Devolve os problemas (vazio se estiver
    tudo certo); a API não arranca com problemas."""
    problemas = []
    autorizada = taxa.taxa_autorizada_por_versao.get(ordem.versao_texto_mandato)
    if autorizada is None:
        problemas.append(
            f"a versão {ordem.versao_texto_mandato} do mandato não autoriza a taxa anual"
        )
    elif autorizada != financeiros.taxa_anual:
        problemas.append(
            f"a taxa anual ({financeiros.taxa_anual}) não é a autorizada pela versão "
            f"{ordem.versao_texto_mandato} do mandato ({autorizada}): mude a versão do texto"
        )
    if formatar_kz(financeiros.taxa_anual) not in ordem.texto_mandato:
        problemas.append("o texto do mandato não diz o valor da taxa anual em vigor")
    return problemas


# --- Versões editáveis no backoffice (O10, RF-BKO-03) ---------------------------------------
#
# Só os financeiros e os limites de cobrança dos lotes (decisão de 20/12/2026): autenticação,
# segurança e os outros grupos ficam no código. Cada versão guarda na tabela `parametro`
# (chave = grupo) os campos editáveis; os outros vêm do valor por omissão. A versão 1 de
# cada grupo é o valor por omissão do código.

# Tipos dos campos, para ler e validar o JSON sem confiar nele.
_DECIMAL, _INTEIRO, _BOOLEANO = "decimal", "inteiro", "booleano"
_DECIMAL_POR_NIVEL, _FAIXA_POR_NIVEL, _CENTIMOS_POR_NIVEL = (
    "decimal_por_nivel",
    "faixa_por_nivel",
    "centimos_por_nivel",
)

# Revisão de segurança B5: os limites de cobrança sem aprovação não podem crescer sem fim.
# Cêntimos (100.000.000.000 Kz). A confirmar com a equipa Kixi.
TETO_COBRANCA_SEM_APROVACAO = 100_000_000_000 * 100

# Revisão B3: aprovar até 10 min antes das 00:00 (Luanda) do dia em que entra em vigor; cada
# processo relê as versões a cada 30 s, por isso todos a têm antes de ela valer.
MARGEM_APROVACAO_PARAMETROS = timedelta(minutes=10)

CAMPOS_EDITAVEIS: dict[str, dict[str, str]] = {
    "financeiros": {
        "comissao_sobre_cabeca": _DECIMAL,
        "parte_kixi_da_comissao": _DECIMAL,
        "max_participantes": _INTEIRO,
        "min_participantes": _INTEIRO,
        "taxa_anual": _INTEIRO,
        "prazo_resposta_banco_dias_uteis": _INTEIRO,
        "dias_antes_instrucao": _INTEIRO,
        "candidaturas_por_hora": _INTEIRO,
        "limite_por_nivel": _DECIMAL_POR_NIVEL,
        "faixas_contribuicao": _FAIXA_POR_NIVEL,
        "salario_minimo_por_nivel": _CENTIMOS_POR_NIVEL,
        "iva_taxa": _DECIMAL,
        "iva_sobre_parte_bancos": _BOOLEANO,
        "dias_uteis_apos_salario": _INTEIRO,
    },
    "liquidacao": {
        "cobranca_max_por_lote": _INTEIRO,
        "cobranca_max_diaria_por_banco": _INTEIRO,
    },
}

PADRAO_POR_GRUPO: dict[str, ParametrosFinanceiros | ParametrosLiquidacao] = {
    "financeiros": PARAMETROS_PADRAO,
    "liquidacao": PARAMETROS_LIQUIDACAO_PADRAO,
}

GruposEditaveis = ParametrosFinanceiros | ParametrosLiquidacao


class ParametrosInvalidos(ValueError):
    """Valores de uma proposta que não se aceitam; `problemas` diz porquê, campo a campo."""

    def __init__(self, problemas: list[str]) -> None:
        super().__init__("; ".join(problemas))
        self.problemas = problemas


def _para_json(tipo: str, valor: object) -> object:
    if tipo == _DECIMAL:
        return str(valor)
    if tipo == _DECIMAL_POR_NIVEL:
        return {str(n): str(v) for n, v in valor.items()}  # type: ignore[attr-defined]
    if tipo == _FAIXA_POR_NIVEL:
        return {str(n): [a, b] for n, (a, b) in valor.items()}  # type: ignore[attr-defined]
    if tipo == _CENTIMOS_POR_NIVEL:
        return {str(n): v for n, v in valor.items()}  # type: ignore[attr-defined]
    return valor


def valores_editaveis(grupo: str, parametros: GruposEditaveis) -> dict[str, object]:
    """Os campos editáveis de um grupo, em JSON (decimais em texto, cêntimos inteiros)."""
    return {
        campo: _para_json(tipo, getattr(parametros, campo))
        for campo, tipo in CAMPOS_EDITAVEIS[grupo].items()
    }


def _inteiro(valor: object, campo: str) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ParametrosInvalidos([f"{campo}: tem de ser um número inteiro"])
    return valor


def _decimal(valor: object, campo: str) -> Decimal:
    if not isinstance(valor, str):
        raise ParametrosInvalidos([f'{campo}: tem de ser um decimal em texto (ex.: "0.01")'])
    try:
        numero = Decimal(valor)
    except ArithmeticError:
        raise ParametrosInvalidos([f"{campo}: decimal inválido"]) from None
    if not numero.is_finite():
        raise ParametrosInvalidos([f"{campo}: decimal inválido"])
    return numero


def _por_nivel(valor: object, campo: str) -> dict[NivelMercado, object]:
    if not isinstance(valor, dict):
        raise ParametrosInvalidos([f"{campo}: tem de ser um objeto por nível"])
    resultado = {}
    for chave, v in valor.items():
        try:
            resultado[NivelMercado(chave)] = v
        except ValueError:
            raise ParametrosInvalidos([f"{campo}: nível desconhecido ({chave})"]) from None
    return resultado


def _de_json(tipo: str, valor: object, campo: str) -> object:
    if tipo == _DECIMAL:
        return _decimal(valor, campo)
    if tipo == _INTEIRO:
        return _inteiro(valor, campo)
    if tipo == _BOOLEANO:
        if not isinstance(valor, bool):
            raise ParametrosInvalidos([f"{campo}: tem de ser verdadeiro ou falso"])
        return valor
    niveis = _por_nivel(valor, campo)
    if tipo == _DECIMAL_POR_NIVEL:
        return {n: _decimal(v, f"{campo}.{n}") for n, v in niveis.items()}
    if tipo == _CENTIMOS_POR_NIVEL:
        return {n: _inteiro(v, f"{campo}.{n}") for n, v in niveis.items()}
    faixas = {}
    for n, v in niveis.items():
        if not isinstance(v, list) or len(v) != 2:
            raise ParametrosInvalidos([f"{campo}.{n}: tem de ser [mínimo, máximo]"])
        faixas[n] = (_inteiro(v[0], f"{campo}.{n}"), _inteiro(v[1], f"{campo}.{n}"))
    return faixas


def aplicar_valores(
    grupo: str, base: GruposEditaveis, valores: dict[str, object], versao: int
) -> GruposEditaveis:
    """`base` com os `valores` (JSON) por cima e a `versao` dada. Campos desconhecidos ou de
    tipo errado são recusados (ParametrosInvalidos); as regras vêm em `validar`."""
    campos = CAMPOS_EDITAVEIS[grupo]
    desconhecidos = sorted(set(valores) - set(campos))
    if desconhecidos:
        raise ParametrosInvalidos([f"campo não editável: {c}" for c in desconhecidos])
    novos = {c: _de_json(campos[c], v, c) for c, v in valores.items()}
    return replace(base, versao=versao, **novos)  # type: ignore[arg-type]


def _entre(
    problemas: list[str], campo: str, valor: Decimal | int, minimo: object, maximo: object
) -> None:
    if not (minimo <= valor <= maximo):  # type: ignore[operator]
        problemas.append(f"{campo}: tem de estar entre {minimo} e {maximo}")


def validar(grupo: str, p: GruposEditaveis) -> list[str]:
    """As regras de cada campo e entre campos. Vazio se a versão for aceitável."""
    problemas: list[str] = []
    if isinstance(p, ParametrosLiquidacao):
        if p.cobranca_max_por_lote <= 0:
            problemas.append("cobranca_max_por_lote: tem de ser positivo")
        if p.cobranca_max_diaria_por_banco > TETO_COBRANCA_SEM_APROVACAO:
            problemas.append("cobranca_max_diaria_por_banco: acima do teto de 100.000.000.000 Kz")
        if p.cobranca_max_diaria_por_banco < p.cobranca_max_por_lote:
            problemas.append("cobranca_max_diaria_por_banco: não pode ser menor do que o do lote")
        return problemas
    _entre(
        problemas,
        "comissao_sobre_cabeca",
        p.comissao_sobre_cabeca,
        Decimal("0.0001"),
        Decimal("0.10"),
    )
    _entre(problemas, "parte_kixi_da_comissao", p.parte_kixi_da_comissao, Decimal(0), Decimal(1))
    _entre(problemas, "min_participantes", p.min_participantes, 2, 12)
    _entre(problemas, "max_participantes", p.max_participantes, 2, 12)
    if p.min_participantes > p.max_participantes:
        problemas.append("min_participantes: não pode ser maior do que o máximo")
    _entre(problemas, "taxa_anual", p.taxa_anual, 0, kz(1_000_000))
    _entre(problemas, "prazo_resposta_banco_dias_uteis", p.prazo_resposta_banco_dias_uteis, 1, 30)
    _entre(problemas, "dias_antes_instrucao", p.dias_antes_instrucao, 1, 20)
    _entre(problemas, "candidaturas_por_hora", p.candidaturas_por_hora, 1, 1000)
    _entre(problemas, "iva_taxa", p.iva_taxa, Decimal(0), Decimal("0.5"))
    _entre(problemas, "dias_uteis_apos_salario", p.dias_uteis_apos_salario, 0, 10)
    for campo, valor in (
        ("comissao_sobre_cabeca", p.comissao_sobre_cabeca),
        ("parte_kixi_da_comissao", p.parte_kixi_da_comissao),
        ("iva_taxa", p.iva_taxa),
    ):
        if valor.as_tuple().exponent < -6:  # type: ignore[operator]
            problemas.append(f"{campo}: no máximo 6 casas decimais")
    if set(p.limite_por_nivel) != set(NivelMercado):
        problemas.append("limite_por_nivel: tem de ter os três níveis")
    for nivel, limite in p.limite_por_nivel.items():
        _entre(problemas, f"limite_por_nivel.{nivel}", limite, Decimal("0.01"), Decimal(1))
    if set(p.faixas_contribuicao) != set(NivelMercado):
        problemas.append("faixas_contribuicao: tem de ter os três níveis")
    else:
        anterior = 0
        for nivel in (NivelMercado.TERCIARIO, NivelMercado.SECUNDARIO, NivelMercado.PRIMARIO):
            minimo, maximo = p.faixas_contribuicao[nivel]
            if minimo <= 0 or minimo > maximo:
                problemas.append(f"faixas_contribuicao.{nivel}: mínimo positivo e até ao máximo")
            if minimo <= anterior:
                problemas.append(
                    f"faixas_contribuicao.{nivel}: tem de começar depois do nível anterior"
                )
            anterior = maximo
    # Vazio (sem mínimo) ou os três níveis: um nível esquecido ficava sem mínimo (revisão B5).
    if p.salario_minimo_por_nivel and set(p.salario_minimo_por_nivel) != set(NivelMercado):
        problemas.append("salario_minimo_por_nivel: vazio ou com os três níveis")
    for nivel, salario in p.salario_minimo_por_nivel.items():
        if salario < 0:
            problemas.append(f"salario_minimo_por_nivel.{nivel}: não pode ser negativo")
    return problemas


def alteracoes(
    grupo: str, atual: GruposEditaveis, proposta: GruposEditaveis
) -> list[tuple[str, object, object]]:
    """(campo, valor atual, valor proposto), em JSON, só dos campos que mudam."""
    antes, depois = valores_editaveis(grupo, atual), valores_editaveis(grupo, proposta)
    return [(c, antes[c], depois[c]) for c in CAMPOS_EDITAVEIS[grupo] if antes[c] != depois[c]]
