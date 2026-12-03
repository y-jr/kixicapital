"""Métricas de negócio para os alertas (RNF-14; `infra/observabilidade/alertas.yml`).

Só etiquetas de cardinalidade baixa: nome da tarefa, código do banco, código curto do
motivo e tipo de exceção. Nunca ids de pessoas, contas, referências nem ficheiros.

As métricas mudam nos processos do worker Celery (as tarefas) e saem por HTTP numa porta
própria (`KIXI_METRICAS_PORTA`, 9101), só na rede interna (`kixi.workers.metricas`).

Com o pool `prefork` (vários processos), usa-se o modo multiprocesso do `prometheus_client`:
`PROMETHEUS_MULTIPROC_DIR` aponta para uma pasta vazia (tmpfs) **antes** do arranque, cada
processo escreve aí os seus valores e o processo principal soma-os no pedido HTTP. Os gauges
usam `mostrecent` (o valor do processo que verificou por último), que é o que se quer de um
balancete ou de uma contagem.
"""

import re

from prometheus_client import Counter, Gauge, Histogram

JOB_FALHAS = Counter(
    "kixi_job_falhas",
    "Tarefas Celery que acabaram em erro (depois das novas tentativas).",
    ["tarefa"],
)
JOB_DURACAO = Histogram(
    "kixi_job_duracao_segundos",
    "Duração das tarefas Celery.",
    ["tarefa"],
    buckets=(0.1, 0.5, 1, 5, 15, 30, 60, 120, 300, 600, 1200),
)
RAZAO_DESEQUILIBRIO = Gauge(
    "kixi_razao_desequilibrio_centimos",
    "Desequilíbrio do razão na última verificação (RF-RAZ-05, TC-14): 0 quando equilibrado.",
    multiprocess_mode="mostrecent",
)
RAZAO_TRANSACOES_DESEQUILIBRADAS = Gauge(
    "kixi_razao_transacoes_desequilibradas",
    "Transações com soma diferente de zero ou com menos de 2 linhas (até 50).",
    multiprocess_mode="mostrecent",
)
RAZAO_ULTIMA_VERIFICACAO = Gauge(
    "kixi_razao_ultima_verificacao_timestamp_segundos",
    "Instante (Unix) da última verificação do balancete.",
    multiprocess_mode="mostrecent",
)
FLG_DIFERENCA = Gauge(
    "kixi_flg_diferenca_centimos",
    "Saldo do último extrato FLG menos o saldo do FLG no razão nessa data (A2): 0 confere.",
    ["banco"],
    multiprocess_mode="mostrecent",
)
FICHEIRO_REJEITADO = Counter(
    "kixi_ficheiro_rejeitado",
    "Retornos e extratos rejeitados (inválidos, divergentes ou mensagem recusada).",
    ["banco", "motivo"],
)
EXCECOES_ABERTAS = Gauge(
    "kixi_excecoes_abertas",
    "Exceções da CLKC por resolver, por tipo (atualizado com o balancete).",
    ["tipo"],
    multiprocess_mode="mostrecent",
)

# Códigos vindos do gateway: curtos, minúsculas e `_` (o `CodigoErro` do gateway). Outra
# coisa conta como `outro`, para a cardinalidade nunca depender do que chega de fora.
_ETIQUETA = re.compile(r"[a-z][a-z0-9_]{0,47}")
_BANCO = re.compile(r"[A-Za-z0-9_-]{1,10}")  # banco.codigo: String(10)
SEM_BANCO = "desconhecido"


def etiqueta_motivo(motivo: str | None) -> str:
    return motivo if motivo and _ETIQUETA.fullmatch(motivo) else "outro"


def etiqueta_banco(codigo: str | None) -> str:
    """O código de um banco conhecido (poucos, públicos); senão `desconhecido`."""
    return codigo if codigo and _BANCO.fullmatch(codigo) else SEM_BANCO


def etiqueta_tarefa(nome: str | None) -> str:
    """O nome registado da tarefa (`kixi.*`, conjunto fechado); senão `outro`."""
    return nome if nome and nome.startswith("kixi.") and len(nome) <= 80 else "outro"


def contar_ficheiro_rejeitado(banco: str | None, motivo: str | None) -> None:
    FICHEIRO_REJEITADO.labels(etiqueta_banco(banco), etiqueta_motivo(motivo)).inc()
