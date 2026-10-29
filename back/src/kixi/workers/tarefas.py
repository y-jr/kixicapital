"""Tarefas agendadas. Cada uma deve ser idempotente (RF-LIQ-06) e auditada (RF-BKO-06)."""

from kixi.workers.celery_app import celery_app


@celery_app.task(name="kixi.liquidacao.gerar_lotes_cobranca")
def gerar_lotes_cobranca() -> None:
    """RF-LIQ-01: lote de contribuições por banco para os ciclos em D-5."""
    raise NotImplementedError


@celery_app.task(name="kixi.liquidacao.liquidar_ciclos_d0")
def liquidar_ciclos_d0() -> None:
    """RF-LIQ-03/05: liquida ciclos reconciliados; abre exceção para os incompletos."""
    raise NotImplementedError


@celery_app.task(name="kixi.candidaturas.expirar")
def expirar_candidaturas() -> None:
    """RF-CAN-05: expira candidaturas sem resposta do banco e liberta vaga e capacidade."""
    raise NotImplementedError


@celery_app.task(name="kixi.faturacao.taxa_anual")
def cobrar_taxa_anual() -> None:
    """RF-FAT-01: inclui a taxa anual no lote do banco no aniversário da primeira ativação."""
    raise NotImplementedError


@celery_app.task(name="kixi.razao.balancete_diario")
def balancete_diario() -> None:
    """RF-RAZ-05: verifica que o razão soma zero e que o FLG bate com o banco; alerta se não."""
    raise NotImplementedError
