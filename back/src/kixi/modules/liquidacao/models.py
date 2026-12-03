"""Tabelas da CLKC (secção 10.1). Migradas na 0007, com os triggers que as protegem:

- `instrucao`: valor, conta, destino, referência e chave nunca mudam; o estado só avança;
- `lote`: total, registos, banco, tipo e autor nunca mudam; a soma das instruções tem de
  bater com o total (verificado no COMMIT); quatro olhos (CHECK); o estado só avança;
- `contribuicao`, `ciclo` e `excecao`: o estado só avança (com as exceções documentadas);
- `ficheiro_bancario` e `excecao_evento`: só de acrescento.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId

TIPOS_LOTE = ("contribuicoes", "pagamentos", "comissoes", "receita", "taxas")
# Lotes que só saem depois de um Financeiro os aprovar (RF-LIQ-04, secção 12).
TIPOS_COM_APROVACAO = ("pagamentos", "comissoes", "receita", "taxas")
TIPOS_EXCECAO = (
    "contribuicao_em_falta",  # regra 6.5: contra o banco do participante
    "incumprimento_reportado",  # regra 6.5: o banco reportou o cliente (bloqueia)
    "envio_falhado",  # o gateway não conseguiu enviar o lote
    "ficheiro_rejeitado",  # retorno inválido (RF-BAN-03, TC-10)
    "referencia_desconhecida",  # retorno com uma referência que não é deste banco
    "valor_divergente",  # retorno com um valor diferente do da instrução
    "pagamento_falhado",  # crédito recusado pelo banco (pagamento, comissão ou receita)
    "balancete_desequilibrado",  # RF-RAZ-05
    # S4, revisão de segurança (contrato v1.1):
    "envio_incerto",  # não se sabe se o banco tem o ficheiro: decide um Financeiro
    "envio_inesperado",  # registar_envio para um lote recusado, revogado ou por aprovar
    "mensagem_recusada",  # envelope que não decifra, expirou ou tem o id errado
    "cobranca_fora_do_padrao",  # lote de cobrança retido para aprovação (M2)
    "conta_destino_em_falta",  # falta a conta de um banco ou da Kixi (M3)
    "retorno_divergente",  # o cabeçalho do retorno não bate com o lote da instrução (L4)
)
ESTADOS_LOTE = (
    "gerado",
    "aprovado",
    "enviado",
    "envio_incerto",
    "concluido",
    "recusado",
    "rejeitado",
)


def _lista(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class Ciclo(ComId, ComDatas, Base):
    """Um mês da kixikila: quem recebe e em que datas (RF-ORD-02). Gerado com a ordem (S3).

    agendado → em_cobranca (D−5) → reconciliado → pago (liquidado em D0, pagamento ordenado)
    → fechado (pagamento confirmado). Em D0 com contribuições em falta: em_cobranca →
    suspenso → reconciliado, quando o crédito chega. cancelado: a kixikila não ativou."""

    __tablename__ = "ciclo"
    __table_args__ = (
        UniqueConstraint("kixikila_id", "numero"),
        UniqueConstraint("kixikila_id", "beneficiario_id"),
        CheckConstraint("numero BETWEEN 1 AND 12", name="numero"),
        CheckConstraint("data_instrucao < data_liquidacao", name="datas"),
        CheckConstraint(
            "estado IN ('agendado', 'em_cobranca', 'reconciliado', 'suspenso', 'pago',"
            " 'fechado', 'cancelado')",
            name="estado_valido",
        ),
    )

    kixikila_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kixikila.id"), index=True)
    numero: Mapped[int] = mapped_column(SmallInteger)
    data_instrucao: Mapped[date]  # D-5
    data_liquidacao: Mapped[date]  # D0 (já ajustada a dia útil)
    beneficiario_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("participacao.id"))
    estado: Mapped[str] = mapped_column(String(20), default="agendado")


class Contribuicao(ComId, ComDatas, Base):
    """A contribuição de um participante num ciclo, criada em D−5 (RF-LIQ-01). O dono e o
    banco são os da participação (FKs compostas): o portal do banco filtra por `banco_id`
    sem sair deste módulo (TC-17)."""

    __tablename__ = "contribuicao"
    __table_args__ = (
        UniqueConstraint("ciclo_id", "participacao_id"),
        ForeignKeyConstraint(
            ["participacao_id", "utilizador_id"],
            ["participacao.id", "participacao.utilizador_id"],
            name="fk_contribuicao_participacao_dono",
        ),
        ForeignKeyConstraint(
            ["participacao_id", "banco_id"],
            ["participacao.id", "participacao.banco_id"],
            name="fk_contribuicao_participacao_banco",
        ),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("estado IN ('pendente', 'creditada', 'falha')", name="estado_valido"),
        CheckConstraint(
            "(estado = 'creditada') = (creditada_em IS NOT NULL)", name="creditada_com_data"
        ),
    )

    ciclo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ciclo.id"))
    participacao_id: Mapped[uuid.UUID]
    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"), index=True)
    valor: Mapped[int]
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    creditada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FicheiroBancario(ComId, ComDatas, Base):
    """Ficheiro enviado ou recebido pelo gateway (RF-BAN-04). O conteúdo fica no MinIO; aqui
    fica o SHA-256, que torna a reimportação um no-op (TC-09). Só de acrescento."""

    __tablename__ = "ficheiro_bancario"
    __table_args__ = (
        CheckConstraint("direcao IN ('envio', 'retorno')", name="direcao"),
        CheckConstraint("sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        CheckConstraint("direcao = 'envio' OR sha256 IS NOT NULL", name="retorno_com_sha256"),
        CheckConstraint("valido OR erro IS NOT NULL", name="invalido_com_erro"),
    )

    banco_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("banco.id"), index=True)
    lote_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("lote.id", use_alter=True), index=True
    )
    direcao: Mapped[str] = mapped_column(String(10))
    nome: Mapped[str | None] = mapped_column(String(200))
    sha256: Mapped[str | None] = mapped_column(String(64), unique=True)
    valido: Mapped[bool]
    erro: Mapped[str | None] = mapped_column(String(60))  # código curto, sem dados pessoais
    caminho_objeto: Mapped[str | None] = mapped_column(String(500))  # MinIO, 10 anos
    registos: Mapped[int] = mapped_column(default=0)
    em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # enviado/recebido


class Lote(ComId, ComDatas, Base):
    """Instruções para um banco (secção 12).

    gerado (por aprovar) → aprovado → enviado → concluido; gerado → recusado (Financeiro);
    aprovado → rejeitado (o ficheiro não chegou a existir no banco); aprovado →
    envio_incerto → enviado | rejeitado (decide um Financeiro). Os de cobrança nascem
    aprovados, sem aprovador (secção 12, a confirmar), salvo se ficarem fora do padrão."""

    __tablename__ = "lote"
    __table_args__ = (
        CheckConstraint(
            "tipo IN ('contribuicoes', 'pagamentos', 'comissoes', 'receita', 'taxas')",
            name="tipo",
        ),
        CheckConstraint(f"estado IN ({_lista(ESTADOS_LOTE)})", name="estado_valido"),
        CheckConstraint("total > 0 AND registos > 0", name="total"),
        CheckConstraint(
            "(gerado_por_operador_id IS NULL) <> (gerado_por_job IS NULL)", name="gerado_por"
        ),
        # RF-LIQ-04, TC-12: quem gerou não aprova.
        CheckConstraint(
            "aprovado_por IS NULL OR gerado_por_operador_id IS NULL"
            " OR aprovado_por <> gerado_por_operador_id",
            name="quatro_olhos",
        ),
        CheckConstraint(
            "estado IN ('gerado', 'recusado') OR (aprovado_em IS NOT NULL"
            " AND (aprovado_por IS NOT NULL OR tipo = 'contribuicoes'))",
            name="aprovado_com_autor",
        ),
        CheckConstraint(
            "(estado = 'recusado') = (recusado_por IS NOT NULL AND motivo_recusa IS NOT NULL)",
            name="recusado_com_motivo",
        ),
        CheckConstraint(
            "estado NOT IN ('enviado', 'concluido')"
            " OR (enviado_em IS NOT NULL AND ficheiro_id IS NOT NULL)",
            name="enviado_com_ficheiro",
        ),
        CheckConstraint("estado <> 'rejeitado' OR erro_envio IS NOT NULL", name="rejeitado"),
    )

    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(20))
    estado: Mapped[str] = mapped_column(String(20), default="gerado", index=True)
    data_valor: Mapped[date]
    total: Mapped[int]
    registos: Mapped[int]
    gerado_por_operador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    gerado_por_job: Mapped[str | None] = mapped_column(String(60))
    aprovado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SHA-256 de "<operador>:<Idempotency-Key>" da aprovação (RNF-11).
    aprovacao_chave: Mapped[str | None] = mapped_column(String(64))
    recusado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    recusado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_recusa: Mapped[str | None] = mapped_column(String(500))
    enviado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ficheiro_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ficheiro_bancario.id"))
    erro_envio: Mapped[str | None] = mapped_column(String(60))
    # SHA-256 de "<operador>:<Idempotency-Key>" da recusa (RNF-11).
    recusa_chave: Mapped[str | None] = mapped_column(String(64))


class Instrucao(ComId, ComDatas, Base):
    """Uma ordem de débito ou crédito dentro de um lote.

    - `referencia`: curta, `[A-Z0-9]{1,35}` (EndToEndId da ISO 20022), única para sempre; o
      banco devolve-a no retorno (chave de idempotência da reconciliação, RF-LIQ-06).
    - `chave`: semântica (ex.: `pag:<ciclo>`), única entre as não revogadas. Gerar duas
      vezes não duplica; um lote recusado revoga as suas instruções e liberta a chave para
      um lote novo, com referências novas.

    pendente → enviada → executada | recusada; pendente | recusada → revogada; numa
    contribuição, recusada → executada (o banco cobre até D0, regra 6.5)."""

    __tablename__ = "instrucao"
    __table_args__ = (
        Index(
            "ux_instrucao_chave_ativa",
            "chave",
            unique=True,
            postgresql_where=text("estado <> 'revogada'"),
        ),
        CheckConstraint("referencia ~ '^[A-Z0-9]{1,35}$'", name="referencia"),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("tipo IN ('debito', 'credito')", name="tipo"),
        CheckConstraint(
            "finalidade IN ('contribuicao', 'pagamento', 'comissao', 'receita', 'taxa_anual')",
            name="finalidade",
        ),
        CheckConstraint(
            "estado IN ('pendente', 'enviada', 'executada', 'recusada', 'revogada')",
            name="estado_valido",
        ),
        CheckConstraint("destino IN ('participante', 'banco', 'kixi')", name="destino"),
        CheckConstraint(
            "(destino = 'participante') = (conta_bancaria_id IS NOT NULL)"
            " AND (destino = 'banco') = (banco_destino_id IS NOT NULL)",
            name="destino_completo",
        ),
        CheckConstraint(
            "(tipo = 'debito') = (finalidade IN ('contribuicao', 'taxa_anual'))"
            " AND (finalidade NOT IN ('contribuicao', 'taxa_anual', 'pagamento')"
            "      OR destino = 'participante')"
            " AND (finalidade <> 'comissao' OR destino = 'banco')"
            " AND (finalidade <> 'receita' OR destino = 'kixi')"
            " AND (finalidade <> 'contribuicao' OR contribuicao_id IS NOT NULL)"
            " AND (finalidade NOT IN ('contribuicao', 'pagamento') OR ciclo_id IS NOT NULL)",
            name="finalidade_coerente",
        ),
        CheckConstraint(
            "estado NOT IN ('executada', 'recusada') OR retorno_em IS NOT NULL",
            name="retorno_com_data",
        ),
    )

    lote_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lote.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10))
    finalidade: Mapped[str] = mapped_column(String(20))
    valor: Mapped[int]
    destino: Mapped[str] = mapped_column(String(20))
    conta_bancaria_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conta_bancaria.id"))
    banco_destino_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("banco.id"))
    ciclo_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ciclo.id"), index=True)
    contribuicao_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contribuicao.id"), index=True
    )
    referencia: Mapped[str] = mapped_column(String(35), unique=True)
    chave: Mapped[str] = mapped_column(String(128))
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    motivo_retorno: Mapped[str | None] = mapped_column(String(40))  # código curto do banco
    retorno_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ficheiro_retorno_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ficheiro_bancario.id")
    )


class Excecao(ComId, ComDatas, Base):
    """Algo que precisa de uma pessoa (regra 6.5, O07). aberta → escalada → resolvida.

    `banco_id` é o responsável (o banco do participante numa contribuição em falta).
    `chave` é semântica e única entre as não resolvidas: um job reexecutado não abre a
    mesma exceção duas vezes."""

    __tablename__ = "excecao"
    __table_args__ = (
        Index(
            "ux_excecao_chave_aberta",
            "chave",
            unique=True,
            postgresql_where=text("estado <> 'resolvida'"),
        ),
        CheckConstraint(f"tipo IN ({_lista(TIPOS_EXCECAO)})", name="tipo"),
        CheckConstraint("estado IN ('aberta', 'escalada', 'resolvida')", name="estado_valido"),
        CheckConstraint(
            "estado <> 'escalada' OR escalada_em IS NOT NULL", name="escalada_com_data"
        ),
        CheckConstraint(
            "(estado = 'resolvida') = (resolvida_em IS NOT NULL)"
            " AND (estado <> 'resolvida' OR resolucao_automatica"
            "      OR (resolvida_por IS NOT NULL AND nota_resolucao IS NOT NULL))",
            name="resolvida_completa",
        ),
        CheckConstraint(
            "tipo <> 'incumprimento_reportado' OR utilizador_id IS NOT NULL",
            name="incumprimento_com_cliente",
        ),
        # L3: desbloquear o cliente exige outra pessoa que não quem reportou ou escalou.
        CheckConstraint(
            "tipo <> 'incumprimento_reportado' OR resolvida_por IS NULL"
            " OR (resolvida_por IS DISTINCT FROM aberta_por"
            "     AND resolvida_por IS DISTINCT FROM escalada_por)",
            name="quatro_olhos",
        ),
    )

    tipo: Mapped[str] = mapped_column(String(40))
    estado: Mapped[str] = mapped_column(String(20), default="aberta", index=True)
    chave: Mapped[str] = mapped_column(String(160))
    banco_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("banco.id"), index=True)
    ciclo_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ciclo.id"), index=True)
    contribuicao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("contribuicao.id"))
    lote_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lote.id"))
    ficheiro_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ficheiro_bancario.id"))
    instrucao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instrucao.id"))
    utilizador_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("utilizador.id"), index=True)
    detalhe: Mapped[str | None] = mapped_column(String(200))  # códigos, sem dados pessoais
    escalada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    resolvida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolvida_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    resolucao_automatica: Mapped[bool] = mapped_column(default=False)
    nota_resolucao: Mapped[str | None] = mapped_column(String(500))
    aberta_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    # SHA-256 de "<operador>:<Idempotency-Key>" (RNF-11, L3).
    escalada_chave: Mapped[str | None] = mapped_column(String(64))
    resolucao_chave: Mapped[str | None] = mapped_column(String(64))


class ExcecaoEvento(ComId, Base):
    """Cronologia de uma exceção (O07). Só de acrescento."""

    __tablename__ = "excecao_evento"
    __table_args__ = (
        CheckConstraint(
            "evento IN ('aberta', 'escalada', 'resolvida', 'resolvida_auto', 'reaberta')",
            name="evento",
        ),
    )

    excecao_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("excecao.id"), index=True)
    evento: Mapped[str] = mapped_column(String(20))
    ator: Mapped[str] = mapped_column(String(80))  # <papel>:<id> ou job:<nome>
    nota: Mapped[str | None] = mapped_column(String(500))
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtratoFlg(ComId, ComDatas, Base):
    """Extrato da conta FLG enviado pelo banco de custódia (contrato v1.1,
    `kixi.liquidacao.importar_extrato`). Único pelo SHA-256; só de acrescento. A
    verificação "FLG = extrato" compara o `saldo_final` com o saldo do FLG no razão na `data`;
    sem um extrato que confira, não se aprovam pagamentos, comissões nem receita (A2)."""

    __tablename__ = "extrato_flg"
    __table_args__ = (
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        CheckConstraint("valido OR erro IS NOT NULL", name="invalido_com_erro"),
        CheckConstraint(
            "NOT valido OR (data IS NOT NULL AND saldo_final IS NOT NULL)", name="valido_completo"
        ),
    )

    banco_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("banco.id"), index=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    nome: Mapped[str | None] = mapped_column(String(200))
    caminho_objeto: Mapped[str | None] = mapped_column(String(500))
    valido: Mapped[bool]
    erro: Mapped[str | None] = mapped_column(String(60))
    data: Mapped[date | None] = mapped_column(index=True)
    saldo_inicial: Mapped[int | None]
    saldo_final: Mapped[int | None]
    movimentos: Mapped[int] = mapped_column(default=0)
    recebido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # O saldo do FLG no razão nessa data, no momento da importação (para a cronologia).
    saldo_razao_na_importacao: Mapped[int | None]


class VerificacaoRazao(ComId, Base):
    """Resultado de cada execução do job de verificação do razão (RF-RAZ-05). O painel O01
    lê o último, sem recalcular o balancete (L6). Só de acrescento."""

    __tablename__ = "verificacao_razao"

    em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    equilibrado: Mapped[bool]
    total: Mapped[int]
    transacoes_desequilibradas: Mapped[int]
    contas_com_natureza_errada: Mapped[int]
    flg_confere: Mapped[bool | None]  # None: sem extrato
