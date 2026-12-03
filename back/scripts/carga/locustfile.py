"""TC-23 (RNF-01, RNF-03): carga da API com participantes simultâneos.

Cada utilizador virtual é um participante da semente (`semente.py`) com a app aberta:
navega entre o mercado (ecrã 07), o detalhe (08), a carteira (11), os movimentos (20), as
notificações (15) e o perfil, com pausas de leitura, e de vez em quando escreve — candidata-se
a uma kixikila com `Idempotency-Key` (às vezes repete o pedido, como uma app sem rede faria),
desiste dela mais tarde (para libertar a vaga) e marca notificações como lidas.

Critério automático (o processo sai com código 1 se falhar):
- p95 das leituras (GET) < 400 ms e das escritas (POST/DELETE) < 800 ms (RNF-01);
- 0 respostas 5xx e 0 respostas inesperadas (401, 403, timeouts, ligações recusadas).
  As respostas de negócio previstas (409 sem vagas / já candidato, 422 fora da capacidade,
  429 do limite por pessoa de candidaturas) contam como corretas.

    # a partir de back/ (guião completo em docs/operacao/testes-carga.md)
    .venv/Scripts/python scripts/carga/semente.py --confirmo staging --renovar
    .venv/Scripts/locust -f scripts/carga/locustfile.py --host http://localhost:8000 \
        --headless -u 500 -r 10 -t 10m --csv scripts/carga/resultados/carga

Variáveis (opcionais): KIXI_CARGA_UTILIZADORES (ficheiro da semente), KIXI_CARGA_P95_LEITURA_MS,
KIXI_CARGA_P95_ESCRITA_MS, KIXI_CARGA_PAUSA_MIN / _MAX (segundos entre ações),
KIXI_CARGA_WORKERS (n.º de workers do Locust em modo distribuído).
"""

from __future__ import annotations

import base64
import itertools
import json
import os
import random
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import quote

from locust import FastHttpUser, between, events, task
from locust.exception import StopUser
from locust.runners import MasterRunner, WorkerRunner
from locust.stats import StatsEntry

API = "/api/v1"
FICHEIRO = Path(
    os.environ.get(
        "KIXI_CARGA_UTILIZADORES", Path(__file__).resolve().parent / "utilizadores.local.json"
    )
)
P95_LEITURA_MS = float(os.environ.get("KIXI_CARGA_P95_LEITURA_MS", "400"))  # RNF-01
P95_ESCRITA_MS = float(os.environ.get("KIXI_CARGA_P95_ESCRITA_MS", "800"))  # RNF-01
PAUSA = (
    float(os.environ.get("KIXI_CARGA_PAUSA_MIN", "2")),
    float(os.environ.get("KIXI_CARGA_PAUSA_MAX", "6")),
)
# Limite por pessoa (parametros: candidaturas_por_hora = 20, contando desistências): o teste
# fica abaixo dele para medir a API e não o limitador.
CANDIDATURAS_POR_HORA = 16
ESCRITAS = {"POST", "PUT", "PATCH", "DELETE"}

_dados: dict[str, Any] = {}
_contador = itertools.count()
_aleatorio = random.Random()  # noqa: S311 (escolhas do teste, nada criptográfico)


def _carregar() -> dict[str, Any]:
    if not _dados:
        if not FICHEIRO.exists():
            raise SystemExit(f"Falta {FICHEIRO}: correr primeiro scripts/carga/semente.py")
        _dados.update(json.loads(FICHEIRO.read_text(encoding="utf-8")))
    return _dados


def _expira_em(token: str) -> float:
    """O `exp` do JWT (só para avisar; quem valida é a API)."""
    corpo = token.split(".")[1]
    return float(json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)))["exp"])


@events.init.add_listener
def _verificar_tokens(environment: Any, **_: Any) -> None:
    """Os tokens de acesso duram 15 min (RNF-08) e o teste não faz refresh (a rotação com
    deteção de reutilização revogaria a sessão se dois utilizadores virtuais partilhassem
    um participante): a corrida tem de acabar antes de expirarem."""
    if isinstance(environment.runner, MasterRunner) or environment.parsed_options is None:
        return
    dados = _carregar()
    restam = min(_expira_em(u["access_token"]) for u in dados["utilizadores"]) - time.time()
    duracao = getattr(environment.parsed_options, "run_time", None) or 0
    if restam < duracao + 30:
        raise SystemExit(
            f"Os tokens expiram em {restam:.0f} s e a corrida dura {duracao} s: correr"
            " `semente.py --renovar` imediatamente antes."
        )


class Participante(FastHttpUser):
    wait_time = between(*PAUSA)

    def on_start(self) -> None:
        dados = _carregar()
        indice = next(_contador)
        runner = self.environment.runner
        if isinstance(runner, WorkerRunner):  # modo distribuído: fatias disjuntas
            indice = indice * int(os.environ.get("KIXI_CARGA_WORKERS", "1")) + runner.worker_index
        if indice >= len(dados["utilizadores"]):
            # Um participante por utilizador virtual: partilhar a sessão não é realista.
            print(f"Só há {len(dados['utilizadores'])} participantes na semente")
            raise StopUser
        eu = dados["utilizadores"][indice]
        self.cabecalhos = {"Authorization": f"Bearer {eu['access_token']}"}
        self.kixikilas: list[dict[str, Any]] = []
        self.cursor_mercado: str | None = None
        self.nao_lidas: list[str] = []
        self.todas: list[str] = []
        self.candidatura: str | None = None
        self.escritas_candidatura: deque[float] = deque()
        # Abrir a app: perfil, ecrã principal (mercado) e o sino.
        self._get("/me")
        self.mercado()
        self._get("/me/notificacoes/nao-lidas")

    # --- auxiliares -------------------------------------------------------------------------

    def _pedido(
        self, metodo: str, caminho: str, nome: str, aceites: set[int], **kwargs: Any
    ) -> Any:
        headers = {**self.cabecalhos, **kwargs.pop("headers", {})}
        with self.client.request(
            metodo,
            API + caminho,
            name=nome,
            headers=headers,
            catch_response=True,
            **kwargs,
        ) as r:
            if r.status_code in aceites:
                r.success()
            elif r.status_code == 0:  # timeout ou ligação recusada/cortada
                r.failure(f"inesperado: ligação ({type(r.error).__name__})")
            elif r.status_code >= 500:
                r.failure(f"5xx: HTTP {r.status_code}")
            else:
                r.failure(f"inesperado: HTTP {r.status_code}")
            return r

    def _get(self, caminho: str, nome: str | None = None) -> Any:
        r = self._pedido("GET", caminho, nome or caminho, {200})
        return r.json() if r.status_code == 200 else None

    def _pode_candidatar(self) -> bool:
        agora = time.monotonic()
        while self.escritas_candidatura and agora - self.escritas_candidatura[0] > 3600:
            self.escritas_candidatura.popleft()
        return len(self.escritas_candidatura) < CANDIDATURAS_POR_HORA

    # --- leituras ---------------------------------------------------------------------------

    @task(6)
    def mercado(self) -> None:
        """Ecrã 07: a 1.ª página do mercado (RNF-16, 30 por omissão) e a capacidade
        disponível (o que a app pede ao abrir)."""
        pagina = self._get("/kixikilas")
        if pagina is not None:
            self.kixikilas = pagina["itens"]
            self.cursor_mercado = pagina["proximo_cursor"]
        self._get("/me/capacidade")

    @task(2)
    def mercado_seguinte(self) -> None:
        """Ecrã 07, deslizar até ao fim: a página seguinte, pelo cursor."""
        if self.cursor_mercado:
            pagina = self._get(
                f"/kixikilas?cursor={quote(self.cursor_mercado)}", "/kixikilas?cursor"
            )
            if pagina is not None:
                self.kixikilas += pagina["itens"]
                self.cursor_mercado = pagina["proximo_cursor"]

    @task(3)
    def detalhe(self) -> None:
        if self.kixikilas:
            k = _aleatorio.choice(self.kixikilas)
            self._get(f"/kixikilas/{k['id']}", "/kixikilas/{id}")

    @task(2)
    def perfil(self) -> None:
        self._get("/me")

    @task(3)
    def carteira(self) -> None:
        self._get("/me/carteira")

    @task(2)
    def movimentos(self) -> None:
        self._get("/me/movimentos")

    @task(1)
    def participacoes(self) -> None:
        self._get("/me/participacoes")

    @task(2)
    def notificacoes(self) -> None:
        caixa = self._get("/me/notificacoes")
        if caixa is not None:
            self.nao_lidas = [n["id"] for n in caixa["itens"] if not n["lida"]]
            self.todas = [n["id"] for n in caixa["itens"]]

    @task(2)
    def sino(self) -> None:
        self._get("/me/notificacoes/nao-lidas")

    # --- escritas ---------------------------------------------------------------------------

    @task(1)
    def marcar_lida(self) -> None:
        """Abrir uma notificação. Repetir numa já lida não muda nada (204)."""
        ids = self.nao_lidas or self.todas
        if not ids:
            return
        notificacao = ids.pop(0) if self.nao_lidas else _aleatorio.choice(ids)
        self._pedido(
            "POST", f"/me/notificacoes/{notificacao}/lida", "/me/notificacoes/{id}/lida", {204}
        )

    @task(2)
    def candidatar_ou_desistir(self) -> None:
        """Ecrãs 09/10 e 17: candidata-se a uma kixikila com vagas; da vez seguinte, desiste
        (a vaga volta ao mercado para os outros, o que mantém a disputa de vagas)."""
        if not self._pode_candidatar():
            return
        if self.candidatura:
            self.escritas_candidatura.append(time.monotonic())
            self._pedido(
                "DELETE",
                f"/candidaturas/{self.candidatura}",
                "/candidaturas/{id}",
                {204, 404, 409, 429},
            )
            self.candidatura = None
            return
        livres = [
            k
            for k in self.kixikilas
            if k["vagas"] > 0 and k["compativel"] and not k["minha_candidatura"]
        ]
        if not livres:
            return
        k = _aleatorio.choice(livres)
        corpo = {"preferencias": _aleatorio.sample(range(1, k["participantes"] + 1), 2)}
        chave = uuid.uuid4().hex
        aceites = {201, 409, 422, 429}
        self.escritas_candidatura.append(time.monotonic())
        r = self._pedido(
            "POST",
            f"/kixikilas/{k['id']}/candidaturas",
            "/kixikilas/{id}/candidaturas",
            aceites,
            json=corpo,
            headers={"Idempotency-Key": chave},
        )
        if r.status_code == 201:
            self.candidatura = r.json()["id"]
            k["minha_candidatura"] = self.candidatura
            if _aleatorio.random() < 0.2 and self._pode_candidatar():
                # A app não recebeu a resposta e repete: tem de dar a mesma candidatura.
                # A repetição também conta para o limite por pessoa (candidaturas/api.py
                # aplica o limite antes de ver a chave de idempotência).
                self.escritas_candidatura.append(time.monotonic())
                repetido = self._pedido(
                    "POST",
                    f"/kixikilas/{k['id']}/candidaturas",
                    "/kixikilas/{id}/candidaturas (repetição)",
                    {201},
                    json=corpo,
                    headers={"Idempotency-Key": chave},
                )
                if repetido.status_code == 201 and repetido.json()["id"] != self.candidatura:
                    repetido.failure("idempotência: a repetição criou outra candidatura")


# --- critério de saída --------------------------------------------------------------------------


def _agregado(environment: Any, escrita: bool) -> StatsEntry:
    total = StatsEntry(environment.stats, "escritas" if escrita else "leituras", "")
    for entrada in environment.stats.entries.values():
        if (entrada.method in ESCRITAS) == escrita:
            total.extend(entrada)
    return total


@events.quitting.add_listener
def _criterio(environment: Any, **_: Any) -> None:
    if isinstance(environment.runner, WorkerRunner):
        return
    leituras, escritas = _agregado(environment, False), _agregado(environment, True)
    erros_5xx = sum(
        e.occurrences for e in environment.stats.errors.values() if "5xx" in str(e.error)
    )
    inesperados = environment.stats.total.num_failures - erros_5xx
    linhas = [
        ("leituras", leituras, P95_LEITURA_MS),
        ("escritas", escritas, P95_ESCRITA_MS),
    ]
    falhou = False
    print("\n=== TC-23 (RNF-01/03) ===")
    for nome, s, limite in linhas:
        p95 = s.get_response_time_percentile(0.95) if s.num_requests else 0
        ok = s.num_requests > 0 and p95 < limite
        falhou |= not ok
        print(
            f"{nome:9} pedidos={s.num_requests:7d} p50={s.median_response_time:5.0f} ms"
            f" p95={p95:5.0f} ms (limite {limite:.0f}) p99="
            f"{s.get_response_time_percentile(0.99) if s.num_requests else 0:5.0f} ms"
            f" rps={s.total_rps:6.1f}  {'OK' if ok else 'FALHOU'}"
        )
    print(f"5xx={erros_5xx} inesperados={inesperados}")
    falhou |= erros_5xx > 0 or inesperados > 0
    print("TC-23:", "FALHOU" if falhou else "OK")
    if falhou:
        environment.process_exit_code = 1
