"""TC-23 (RNF-01/03): semente dos utilizadores do teste de carga.

Cria, pela própria API (em processo, com a BD e o Redis do ambiente `KIXI_*`):

- N participantes registados, com o telefone verificado (OTP), a validação bancária aprovada
  (salário de 850.000 Kz) e uma sessão aberta (login + 2FA por SMS);
- K kixikilas publicadas (quatro olhos: um operador cria, outro publica), para o mercado e
  as candidaturas terem com que trabalhar;
- o ficheiro JSON com os tokens (acesso + refresh) que o `locustfile.py` usa.

    # a partir de back/, com as mesmas variáveis KIXI_* da API (dev ou staging; recusa produção).
    # --confirmo tem de repetir o KIXI_AMBIENTE (contra correr no ambiente errado por engano).
    .venv/Scripts/python scripts/carga/semente.py --confirmo staging --utilizadores 500
    # imediatamente antes de cada corrida: renova os tokens (o acesso dura 15 min, RNF-08)
    .venv/Scripts/python scripts/carga/semente.py --confirmo staging --renovar
    # no fim: suspende os participantes, desativa os operadores e apaga o ficheiro
    .venv/Scripts/python scripts/carga/semente.py --confirmo staging --limpar

Operadores: a semente cria 3 (dois kixi_operador para os quatro olhos e um banco_analista),
com palavra-passe aleatória, e entra com o login real (palavra-passe + TOTP, RF-BKO-07). No
fim (mesmo se falhar a meio) termina-lhes a sessão e desativa-os, com a auditoria a registar
o ator `cli:semente-carga`.

Porque é que não bate nos limites por IP (RNF-09)? A semente não passa pela rede: chama a app
em processo (httpx.ASGITransport), como os testes de integração, e cada participante usa um
endereço de origem próprio da gama de testes de desempenho 198.18.0.0/15 (RFC 2544), posto no
`scope["client"]` do ASGI. Nada é desligado na API nem no proxy, e não se usa X-Forwarded-For.
Os códigos SMS ficam num mensageiro em memória (não sai nenhum SMS nem e-mail da semente);
as notificações do outbox, essas, ficam para o worker — em staging, `KIXI_SMS_DRIVER=nenhum`
(ver docs/operacao/testes-carga.md).

O ficheiro de saída tem tokens de sessão e a palavra-passe (aleatória, uma por execução) dos
participantes: é criado com permissões 0600, fica fora do git (`.gitignore` desta pasta) e é
apagado pelo `--limpar`. Não tem dados pessoais (os participantes são fictícios).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import re
import secrets
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

AQUI = Path(__file__).resolve().parent
SAIDA_PADRAO = AQUI / "utilizadores.local.json"
SALARIO = 85_000_000  # 850.000 Kz em cêntimos (mockup B04)
CONTRIBUICAO = 10_000_000  # 100.000 Kz em cêntimos: compatível no nível terciário (≤ 255.000)
_REDE_ORIGENS = ipaddress.ip_network("198.18.0.0/15")  # RFC 2544: testes de desempenho


ATOR = "cli:semente-carga"
# Origens 0 a 9: operadores e pedidos avulsos; a partir de 10, um por participante.
_ORIGEM_PARTICIPANTE = 10


def _origem(i: int) -> tuple[str, int]:
    """Um endereço de origem por "máquina" (o limite por IP é de cada uma)."""
    return (str(_REDE_ORIGENS[1000 + i]), 40000 + i % 20000)


class MensageiroPorDestino:
    """Guarda os SMS por destino, para várias inscrições em paralelo (o `MensageiroMemoria`
    dos testes só sabe "o último")."""

    def __init__(self) -> None:
        self.por_destino: dict[str, list[str]] = {}

    async def enviar(self, mensagem: Any) -> None:
        if mensagem.canal == "sms":
            digitos = re.sub(r"\D", "", mensagem.destino)[-9:]
            self.por_destino.setdefault(digitos, []).append(mensagem.texto)

    async def entregar(self, mensagem: Any) -> None:
        await self.enviar(mensagem)

    def codigo(self, telefone: str) -> str:
        digitos = re.sub(r"\D", "", telefone)[-9:]
        for texto in reversed(self.por_destino.get(digitos, [])):
            if m := re.search(r"\b(\d{6})\b", texto):
                return m.group(1)
        raise RuntimeError("SMS com o código não encontrado")


def _app(mensageiro: MensageiroPorDestino) -> Any:
    from kixi.main import create_app
    from kixi.modules.notificacoes.service import get_mensageiro

    app = create_app()

    async def _mensageiro() -> MensageiroPorDestino:
        return mensageiro

    app.dependency_overrides[get_mensageiro] = _mensageiro
    return app


def _cliente(app: Any, i: int) -> httpx.AsyncClient:
    transporte = httpx.ASGITransport(app=app, client=_origem(i))
    return httpx.AsyncClient(transport=transporte, base_url="http://kixi.carga", timeout=60)


def _ok(r: httpx.Response, *esperados: int) -> dict[str, Any] | list[Any]:
    if r.status_code not in (esperados or (200,)):
        raise RuntimeError(f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text}")
    return r.json() if r.content else {}


class Operadores:
    """Os operadores desta execução: criados pelo serviço (como o `kixi.cli criar-operador`),
    com palavra-passe aleatória que não sai do processo, e com sessão pelo login real com
    TOTP. `fechar()` termina as sessões e desativa-os."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.criados: list[dict[str, Any]] = []

    async def novo(self, papel: Any, banco: uuid.UUID | None, etiqueta: str) -> dict[str, str]:
        import pyotp

        from kixi.core.contexto import em_contexto
        from kixi.core.db import SessionLocal
        from kixi.modules.identidade.service import criar_operador

        email = f"carga.{etiqueta}.{secrets.token_hex(4)}@exemplo.ao"
        palavra_passe = secrets.token_urlsafe(24)
        with em_contexto(ATOR):
            async with SessionLocal() as session:
                operador_id, uri = await criar_operador(
                    session,
                    nome=f"Operador carga {etiqueta}",
                    email=email,
                    papel=papel,
                    palavra_passe=palavra_passe,
                    banco_id=banco,
                )
        registo: dict[str, Any] = {"id": str(operador_id), "refresh_token": None}
        self.criados.append(registo)
        async with _cliente(self.app, len(self.criados)) as api:
            tokens = _ok(
                await api.post(
                    "/api/v1/auth/operador/login",
                    json={
                        "email": email,
                        "palavra_passe": palavra_passe,
                        "codigo_totp": pyotp.parse_uri(uri).now(),
                    },
                )
            )
        assert isinstance(tokens, dict)
        registo["refresh_token"] = tokens["refresh_token"]
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    async def fechar(self) -> None:
        async with _cliente(self.app, 0) as api:
            for o in self.criados:
                if o["refresh_token"]:
                    await api.post("/api/v1/auth/sair", json={"refresh_token": o["refresh_token"]})
        await desativar_operadores([o["id"] for o in self.criados])


async def desativar_operadores(ids: list[str]) -> None:
    """Sem endpoint de gestão de operadores (fica para o backoffice): UPDATE direto, na
    transação auditada pelo trigger da BD (RF-BKO-06), com o ator da semente."""
    await _sql(
        "desativar_operadores_carga",
        "UPDATE operador SET ativo = false WHERE id = ANY(CAST(:ids AS uuid[])) AND ativo",
        ids,
    )


async def _sql(acao: str, instrucao: str, ids: list[str]) -> None:
    from sqlalchemy import text

    from kixi.core.contexto import em_contexto
    from kixi.core.db import SessionLocal
    from kixi.modules.auditoria.service import com_acao

    if not ids:
        return
    with em_contexto(ATOR):
        async with SessionLocal() as session:
            async with com_acao(session, acao):
                await session.execute(text(instrucao), {"ids": ids})
            await session.commit()


async def _banco(app: Any, codigo: str | None) -> uuid.UUID:
    """O banco dos participantes: o indicado, ou o primeiro ativo. Não cria bancos (fora de
    dev, um banco sem conta de destino impede a API de arrancar)."""
    async with _cliente(app, 0) as api:
        bancos = _ok(await api.get("/api/v1/bancos"))
    assert isinstance(bancos, list)
    for b in bancos:
        if codigo is None or b.get("codigo") == codigo:
            return uuid.UUID(b["id"])
    raise SystemExit(f"Banco {codigo or '(qualquer)'} não encontrado em /bancos")


async def _kixikilas(
    app: Any, operadores: Operadores, banco: uuid.UUID, quantas: int, participantes: int
) -> list[str]:
    from kixi.core.security import Papel

    criador = await operadores.novo(Papel.KIXI_OPERADOR, None, "criador")
    publicador = await operadores.novo(Papel.KIXI_OPERADOR, None, "publicador")
    hoje = date.today()
    depois = hoje + timedelta(days=40)  # dia 1 do mês seguinte (como em tests/integration)
    inicio = date(depois.year + depois.month // 12, depois.month % 12 + 1, 1)
    ids = []
    async with _cliente(app, 5) as api:
        for _ in range(quantas):
            k = _ok(
                await api.post(
                    "/api/v1/admin/kixikilas",
                    headers=criador,
                    json={
                        "banco_criador_id": str(banco),
                        "nivel": "terciario",
                        "contribuicao_mensal": CONTRIBUICAO,
                        "participantes": participantes,
                        "data_inicio": inicio.isoformat(),
                        "candidaturas_ate": (hoje + timedelta(days=20)).isoformat(),
                    },
                ),
                201,
            )
            assert isinstance(k, dict)
            _ok(await api.post(f"/api/v1/admin/kixikilas/{k['id']}/publicar", headers=publicador))
            ids.append(k["id"])
    return ids


async def _registar(
    app: Any,
    mensageiro: MensageiroPorDestino,
    banco: uuid.UUID,
    i: int,
    etiqueta: str,
    palavra_passe: str,
) -> dict[str, Any]:
    """Registo → OTP → login → 2FA, pela API, como a app faria."""
    sufixo = f"{secrets.randbelow(10**8):08d}"
    nome = f"Participante Carga {etiqueta} {i:05d}"
    pedido = {
        "nome_completo": nome,
        "data_nascimento": "1990-05-17",
        "bilhete_identidade": f"0{sufixo}LA042",
        "nif": f"54{sufixo}",
        "telefone": f"9 {sufixo[:2]} {sufixo[2:5]} {sufixo[5:]}",
        "email": f"carga.{etiqueta}.{i:05d}.{sufixo}@exemplo.ao",
        "banco_id": str(banco),
        "numero_conta": f"AO06 0040 0000 {sufixo} 1019 7",
        "palavra_passe": palavra_passe,
        "aceita_termos_versao": "1.0",
        "aceita_partilha_com_banco": True,
        "aceita_debito_autorizado": True,
    }
    async with _cliente(app, _ORIGEM_PARTICIPANTE + i) as api:
        corpo = _ok(await api.post("/api/v1/auth/registo", json=pedido), 201)
        assert isinstance(corpo, dict)
        _ok(
            await api.post(
                "/api/v1/auth/otp/verificar",
                json={
                    "desafio_id": corpo["desafio_id"],
                    "codigo": mensageiro.codigo(pedido["telefone"]),
                },
            ),
            204,
        )
        desafio = _ok(
            await api.post(
                "/api/v1/auth/login",
                json={"identificador": pedido["email"], "palavra_passe": palavra_passe},
            )
        )
        assert isinstance(desafio, dict)
        tokens = _ok(
            await api.post(
                "/api/v1/auth/2fa",
                json={
                    "desafio_id": desafio["desafio_id"],
                    "codigo": mensageiro.codigo(pedido["telefone"]),
                },
            )
        )
    assert isinstance(tokens, dict)
    return {
        "i": i,
        "nome": nome,
        "id": corpo["utilizador_id"],
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
    }


async def _validar(app: Any, analista: dict[str, str], nomes: set[str]) -> int:
    """O banco aprova as validações pendentes destes participantes (S1)."""
    aprovadas = 0
    async with _cliente(app, 6) as api:
        pagina = 0
        while nomes:
            fila = _ok(
                await api.get(
                    "/api/v1/banco/validacoes",
                    headers=analista,
                    params={"estado": "pendente", "pagina": pagina},
                )
            )
            assert isinstance(fila, list)
            if not fila:
                break
            minhas = [v for v in fila if v["cliente"] in nomes]
            for v in minhas:
                _ok(
                    await api.post(
                        f"/api/v1/banco/validacoes/{v['id']}/decisao",
                        headers=analista,
                        json={
                            "aprovado": True,
                            "salario_mensal_liquido": SALARIO,
                            "titularidade_confirmada": True,
                            "credito_regular": True,
                        },
                    ),
                    204,
                )
                nomes.discard(v["cliente"])
                aprovadas += 1
            # As aprovadas saem da fila de pendentes: só se avança de página se nada mudou.
            if not minhas:
                pagina += 1
    return aprovadas


def _confirmar_ambiente(confirmo: str) -> None:
    """Nunca em produção, e só no ambiente que quem corre escreveu em `--confirmo`.

    Não há na BD nenhum marcador do ambiente: a única defesa contra uma configuração de
    staging apontada para a BD de produção é a regra de operação de que staging nunca
    partilha a BD (nem o Redis) de produção (docs/operacao/testes-carga.md)."""
    from kixi.config import get_settings

    ambiente = get_settings().ambiente
    if ambiente == "producao" or confirmo == "producao":
        raise SystemExit("A semente de carga não corre em produção (só dev ou staging).")
    if confirmo != ambiente:
        raise SystemExit(f"--confirmo {confirmo} não coincide com KIXI_AMBIENTE={ambiente}.")


async def semear(args: argparse.Namespace) -> None:
    from kixi.core.security import Papel

    etiqueta = secrets.token_hex(3)
    palavra_passe = secrets.token_urlsafe(18)  # uma por execução; só no ficheiro de saída
    mensageiro = MensageiroPorDestino()
    app = _app(mensageiro)
    operadores = Operadores(app)
    try:
        banco = await _banco(app, args.banco_codigo)
        t0 = time.perf_counter()
        kixikilas = await _kixikilas(app, operadores, banco, args.kixikilas, args.participantes)
        print(f"{len(kixikilas)} kixikilas publicadas ({time.perf_counter() - t0:.0f} s)")

        limite = asyncio.Semaphore(args.paralelo)

        async def um(i: int) -> dict[str, Any]:
            async with limite:
                return await _registar(app, mensageiro, banco, i, etiqueta, palavra_passe)

        t0 = time.perf_counter()
        utilizadores = await asyncio.gather(*(um(i) for i in range(args.utilizadores)))
        print(f"{len(utilizadores)} participantes com sessão ({time.perf_counter() - t0:.0f} s)")

        t0 = time.perf_counter()
        analista = await operadores.novo(Papel.BANCO_ANALISTA, banco, "analista")
        aprovadas = await _validar(app, analista, {u["nome"] for u in utilizadores})
        print(f"{aprovadas} validações aprovadas ({time.perf_counter() - t0:.0f} s)")
        if aprovadas != len(utilizadores):
            raise SystemExit("Nem todas as validações foram aprovadas")
    finally:
        await operadores.fechar()
        print(
            f"{len(operadores.criados)} operadores da semente com a sessão terminada e desativados"
        )

    _gravar(
        args.saida,
        {
            "banco_id": str(banco),
            "kixikilas": kixikilas,
            "palavra_passe": palavra_passe,
            "operadores": [o["id"] for o in operadores.criados],
            "utilizadores": [
                {k: u[k] for k in ("id", "access_token", "refresh_token")} for u in utilizadores
            ],
        },
    )


async def limpar(args: argparse.Namespace) -> None:
    """Suspende os participantes da semente (deixam de entrar e de renovar a sessão),
    desativa os operadores (se o fim da semente não o tiver feito) e apaga o ficheiro."""
    dados = json.loads(args.saida.read_text(encoding="utf-8"))
    participantes = [u["id"] for u in dados["utilizadores"]]
    await _sql(
        "suspender_participantes_carga",
        "UPDATE utilizador SET estado = 'suspenso'"
        " WHERE id = ANY(CAST(:ids AS uuid[])) AND estado <> 'suspenso'",
        participantes,
    )
    await desativar_operadores(dados.get("operadores", []))
    args.saida.unlink()
    print(f"{len(participantes)} participantes suspensos; {args.saida} apagado")


async def renovar(args: argparse.Namespace) -> None:
    """Roda o refresh de cada participante (RNF-08), cada um com a sua origem, para os
    tokens de acesso começarem a corrida com 15 minutos de vida."""
    dados = json.loads(args.saida.read_text(encoding="utf-8"))
    app = _app(MensageiroPorDestino())
    limite = asyncio.Semaphore(args.paralelo)

    async def um(i: int, u: dict[str, Any]) -> None:
        async with limite, _cliente(app, _ORIGEM_PARTICIPANTE + i) as api:
            tokens = _ok(
                await api.post("/api/v1/auth/refresh", json={"refresh_token": u["refresh_token"]})
            )
        assert isinstance(tokens, dict)
        u["access_token"] = tokens["access_token"]
        u["refresh_token"] = tokens["refresh_token"]

    t0 = time.perf_counter()
    await asyncio.gather(*(um(i, u) for i, u in enumerate(dados["utilizadores"])))
    print(f"{len(dados['utilizadores'])} sessões renovadas ({time.perf_counter() - t0:.0f} s)")
    _gravar(args.saida, dados)


def _gravar(caminho: Path, dados: dict[str, Any]) -> None:
    """Só o dono lê e escreve (0600), também quando o ficheiro já existia. No Windows o modo
    só controla o "só de leitura"; aí vale a ACL da pasta do utilizador."""
    descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as ficheiro:
        json.dump(dados, ficheiro, indent=1)
    with contextlib.suppress(OSError):
        os.chmod(caminho, 0o600)
    print(f"Gravado em {caminho} (tokens de sessão: apagar no fim com --limpar)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--utilizadores", type=int, default=500)
    parser.add_argument("--kixikilas", type=int, default=30)
    parser.add_argument("--participantes", type=int, default=6, help="por kixikila")
    parser.add_argument("--banco-codigo", help="código do banco (por omissão, o 1.º ativo)")
    parser.add_argument("--paralelo", type=int, default=16, help="inscrições em simultâneo")
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    parser.add_argument(
        "--confirmo",
        required=True,
        choices=["dev", "staging"],
        help="o ambiente onde se quer correr; tem de ser igual a KIXI_AMBIENTE",
    )
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--renovar", action="store_true", help="renova os tokens de --saida")
    modo.add_argument(
        "--limpar", action="store_true", help="suspende/desativa o que está em --saida e apaga-o"
    )
    args = parser.parse_args()
    _confirmar_ambiente(args.confirmo)
    passo = renovar if args.renovar else limpar if args.limpar else semear
    asyncio.run(passo(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
