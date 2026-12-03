"""RNF-14: métricas do worker (sem BD). Falha de uma tarefa → `kixi_job_falhas_total`,
duração no histograma, etiquetas de cardinalidade baixa, servidor HTTP e modo multiprocesso
do prefork (vários processos somados num só `/metrics`)."""

import os
import socket
import subprocess
import sys
import textwrap
import urllib.request
from pathlib import Path

import pytest
from prometheus_client import REGISTRY

from kixi.core import metricas
from kixi.modules.razao.service import Verificacao
from kixi.workers import metricas as worker_metricas
from kixi.workers.celery_app import celery_app


def _valor(nome: str, **etiquetas: str) -> float:
    return REGISTRY.get_sample_value(nome, etiquetas) or 0.0


@celery_app.task(name="kixi.teste.falha_sempre")
def _falha_sempre() -> None:
    raise RuntimeError("falha de teste")


@celery_app.task(name="kixi.teste.corre_bem")
def _corre_bem() -> int:
    return 1


def test_tarefa_que_falha_conta_e_a_que_corre_bem_nao() -> None:
    job_mau, job_bom = "kixi.teste.falha_sempre", "kixi.teste.corre_bem"
    falhas = _valor("kixi_job_falhas_total", tarefa=job_mau)
    duracoes = _valor("kixi_job_duracao_segundos_count", tarefa=job_mau)
    assert _falha_sempre.apply().failed()
    assert _corre_bem.apply().successful()
    assert _valor("kixi_job_falhas_total", tarefa=job_mau) == falhas + 1
    assert _valor("kixi_job_falhas_total", tarefa=job_bom) == 0
    assert _valor("kixi_job_duracao_segundos_count", tarefa=job_mau) == duracoes + 1
    assert _valor("kixi_job_duracao_segundos_count", tarefa=job_bom) >= 1


def test_etiquetas_nao_dependem_do_que_chega_de_fora() -> None:
    assert metricas.etiqueta_motivo("assinatura_invalida") == "assinatura_invalida"
    for mau in (None, "", "Conta 004000001234567", "x" * 60, "a@b.ao", "IBAN AO06"):
        assert metricas.etiqueta_motivo(mau) == "outro"
    assert metricas.etiqueta_banco("BAI") == "BAI"
    assert metricas.etiqueta_banco("banco com espaços") == "desconhecido"
    assert metricas.etiqueta_banco(None) == "desconhecido"
    assert metricas.etiqueta_tarefa("kixi.liquidacao.gerar_lotes_cobranca").startswith("kixi.")
    assert metricas.etiqueta_tarefa("celery.chord_unlock") == "outro"


def test_desequilibrio_e_zero_so_quando_equilibrado() -> None:
    assert Verificacao(total=0).desequilibrio == 0
    assert Verificacao(total=-250, transacoes_desequilibradas=["t"]).desequilibrio == 250
    # Duas transações que se anulam: o total dá zero, mas o gauge não.
    anuladas = Verificacao(total=0, transacoes_desequilibradas=["a", "b"], soma_desequilibradas=2)
    assert anuladas.desequilibrio == 2
    assert Verificacao(total=0, transacoes_desequilibradas=["sem_linhas"]).desequilibrio == 1


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_servidor_serve_as_metricas_e_desliga_com_porta_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker_metricas, "_servidor", None)
    assert worker_metricas.iniciar_servidor(porta=0) is None
    porta = _porta_livre()
    servidor = worker_metricas.iniciar_servidor(porta=porta, endereco="127.0.0.1")
    try:
        assert worker_metricas.iniciar_servidor(porta=porta) is servidor  # uma vez só
        metricas.contar_ficheiro_rejeitado("BAI", "total_divergente")
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/metrics", timeout=5) as r:
            corpo = r.read().decode()
        assert 'kixi_ficheiro_rejeitado_total{banco="BAI",motivo="total_divergente"}' in corpo
        for nome in (
            "kixi_job_falhas_total",
            "kixi_razao_desequilibrio_centimos",
            "kixi_flg_diferenca_centimos",
            "kixi_excecoes_abertas",
        ):
            assert f"# TYPE {nome.removesuffix('_total')}" in corpo
    finally:
        servidor.shutdown()
        servidor.server_close()
        monkeypatch.setattr(worker_metricas, "_servidor", None)


def test_porta_ocupada_nao_impede_o_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_metricas, "_servidor", None)
    with socket.socket() as ocupado:
        ocupado.bind(("127.0.0.1", 0))
        ocupado.listen()
        porta = ocupado.getsockname()[1]
        assert worker_metricas.iniciar_servidor(porta=porta, endereco="127.0.0.1") is None


def test_limpeza_da_pasta_so_deixa_o_processo_atual(tmp_path: Path) -> None:
    for nome in ("counter_11.db", "gauge_mostrecent_11.db", "counter_22.db", "outro.txt"):
        (tmp_path / nome).write_bytes(b"")
    assert worker_metricas.limpar_pasta_multiprocesso(tmp_path, 22) == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["counter_22.db", "outro.txt"]


_FILHOS = textwrap.dedent(
    """
    import multiprocessing, sys

    def filho(n):
        from kixi.core import metricas
        metricas.contar_ficheiro_rejeitado("BAI", "total_divergente")
        metricas.RAZAO_DESEQUILIBRIO.set(n)

    if __name__ == "__main__":
        for n in (0, 5):  # o último a verificar ganha (mostrecent), não a soma
            p = multiprocessing.Process(target=filho, args=(n,))
            p.start(); p.join()
        from prometheus_client import generate_latest
        from kixi.workers.metricas import registo_a_expor
        sys.stdout.write(generate_latest(registo_a_expor()).decode())
    """
)


def test_prefork_soma_os_processos_e_o_gauge_e_o_mais_recente(tmp_path: Path) -> None:
    pasta = tmp_path / "prom"
    pasta.mkdir()
    script = tmp_path / "filhos.py"
    script.write_text(_FILHOS, encoding="utf-8")
    ambiente = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(pasta)}
    saida = subprocess.run(  # noqa: S603 - o próprio interpretador com um script do teste
        [sys.executable, str(script)],
        env=ambiente,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    assert 'kixi_ficheiro_rejeitado_total{banco="BAI",motivo="total_divergente"} 2.0' in saida
    assert "kixi_razao_desequilibrio_centimos 5.0" in saida


def test_tc14_verificacao_do_balancete_cabe_nos_5_minutos() -> None:
    """TC-14: alerta em < 5 min. A verificação corre de 2 em 2 min (por omissão) e o
    intervalo nunca pode passar de 4 (mais o scrape do Prometheus)."""
    from pydantic import ValidationError

    from kixi.config import Settings

    agenda = celery_app.conf.beat_schedule["verificar-equilibrio"]["schedule"]
    assert agenda.minute == set(range(0, 60, 2))
    with pytest.raises(ValidationError):
        Settings(ambiente="dev", balancete_intervalo_minutos=5)
