from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kixi.config import get_settings
from kixi.core.contexto import CABECALHO_CORRELACAO, MiddlewareContexto
from kixi.core.errors import registar_handlers
from kixi.core.registos import configurar_registos
from kixi.modules.administracao import api as administracao
from kixi.modules.auditoria import api as auditoria
from kixi.modules.candidaturas import api as candidaturas
from kixi.modules.carteira import api as carteira
from kixi.modules.elegibilidade import api as elegibilidade
from kixi.modules.faturacao import api as faturacao
from kixi.modules.identidade import api as identidade
from kixi.modules.identidade.sessao_web import CABECALHO_CLIENTE
from kixi.modules.liquidacao import api as liquidacao
from kixi.modules.mercado import api as mercado
from kixi.modules.notificacoes import api as notificacoes
from kixi.modules.onboarding import api as onboarding
from kixi.modules.parametros import api as parametros
from kixi.modules.razao import api as razao
from kixi.modules.relatorios import api as relatorios

API_V1 = "/api/v1"


@asynccontextmanager
async def _arranque(app: FastAPI) -> AsyncIterator[None]:
    """Fora de dev, a API não arranca sem conta de destino para cada banco ativo e para a
    Kixi (M3, revisão S4; o esquema já foi validado em `config.py`). Em nenhum ambiente
    arranca com uma taxa anual que o texto atual do mandato não autorize (M2, revisão S5)."""
    from kixi.modules.parametros.service import taxa_e_mandato_incoerentes

    if problemas := taxa_e_mandato_incoerentes():
        raise RuntimeError("; ".join(problemas))
    if get_settings().ambiente != "dev":
        from kixi.core.db import SessionLocal
        from kixi.modules.liquidacao.service import contas_destino_em_falta

        async with SessionLocal() as session:
            em_falta = await contas_destino_em_falta(session)
        if em_falta:
            raise RuntimeError(f"KIXI_CONTAS_DESTINO sem conta para: {', '.join(em_falta)}")
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configurar_registos()  # logs JSON com o id de correlação (RNF-14)
    app = FastAPI(
        title="Kixi Capital API",
        version="0.1.0",
        description="Poupança coletiva rotativa (kixikila) integrada com os bancos.",
        lifespan=_arranque,
    )
    # Só origens explícitas (`config.py` recusa "*") e só os cabeçalhos que as apps usam.
    # Credenciais (o cookie do refresh token) só em dev, entre as portas de localhost: fora
    # de dev as apps chamam a API na própria origem e nenhum pedido entre origens leva o
    # cookie nem lê a resposta com ele (revisão de segurança pós-S6, A1). `X-Kixi-Cliente`
    # não é "simples": entre origens, obriga a um preflight.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origens,
        allow_credentials=settings.ambiente == "dev",
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Accept-Language",
            "Idempotency-Key",
            CABECALHO_CORRELACAO,
            CABECALHO_CLIENTE,
        ],
        expose_headers=[CABECALHO_CORRELACAO],
    )
    # Adicionado depois do CORS, fica por fora: o contexto existe em todo o pedido.
    app.add_middleware(MiddlewareContexto)
    registar_handlers(app)

    for modulo in (
        identidade,
        onboarding,
        mercado,
        candidaturas,
        elegibilidade,
        liquidacao,
        razao,
        faturacao,
        carteira,
        notificacoes,
        relatorios,
        auditoria,
        parametros,
        administracao,
    ):
        app.include_router(modulo.router, prefix=API_V1)

    @app.get("/health", tags=["sistema"])
    async def health() -> dict[str, str]:
        return {"estado": "ok", "ambiente": settings.ambiente}

    return app


app = create_app()
