import os

from celery import Celery

celery_app = Celery("kixi_bank_gateway",
                    broker=os.environ.get("KIXI_REDIS_URL", "redis://localhost:6379/0"))
celery_app.conf.task_routes = {"gateway.*": {"queue": "gateway"}}


@celery_app.task(name="gateway.enviar_lote")
def enviar_lote(banco: str, lote_id: str) -> None:
    """Gera o ficheiro (formato.gerar_ficheiro), guarda-o no MinIO e envia pelo adaptador."""
    raise NotImplementedError("RF-LIQ-01")


@celery_app.task(name="gateway.recolher_retornos")
def recolher_retornos(banco: str) -> None:
    """Valida cada retorno (formato.ler_retorno) e publica o resultado para a CLKC."""
    raise NotImplementedError("RF-LIQ-02")
