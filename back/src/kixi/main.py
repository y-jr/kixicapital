from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kixi.config import get_settings
from kixi.core.contexto import CABECALHO_CORRELACAO, MiddlewareContexto
from kixi.core.errors import registar_handlers
from kixi.modules.auditoria import api as auditoria
from kixi.modules.candidaturas import api as candidaturas
from kixi.modules.elegibilidade import api as elegibilidade
from kixi.modules.faturacao import api as faturacao
from kixi.modules.identidade import api as identidade
from kixi.modules.liquidacao import api as liquidacao
from kixi.modules.mercado import api as mercado
from kixi.modules.onboarding import api as onboarding
from kixi.modules.parametros import api as parametros
from kixi.modules.razao import api as razao
from kixi.modules.relatorios import api as relatorios

API_V1 = "/api/v1"


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Kixi Capital API",
        version="0.1.0",
        description="Poupança coletiva rotativa (kixikila) integrada com os bancos.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origens,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[CABECALHO_CORRELACAO],
    )
    # Adicionado depois do CORS, fica por fora: o contexto existe em todo o pedido.
    app.add_middleware(MiddlewareContexto)
    registar_handlers(app)

    for modulo in (identidade, onboarding, mercado, candidaturas, elegibilidade, liquidacao,
                   razao, faturacao, relatorios, auditoria, parametros):
        app.include_router(modulo.router, prefix=API_V1)

    @app.get("/health", tags=["sistema"])
    async def health() -> dict[str, str]:
        return {"estado": "ok", "ambiente": settings.ambiente}

    return app


app = create_app()
