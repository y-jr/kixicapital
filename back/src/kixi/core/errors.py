"""Erros no formato RFC 9457 (application/problem+json)."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ErroNegocio(Exception):
    """Erro de regra de negócio, devolvido ao cliente com um código estável."""

    def __init__(self, codigo: str, detalhe: str, status: int = 422) -> None:
        super().__init__(detalhe)
        self.codigo = codigo
        self.detalhe = detalhe
        self.status = status


def _problema(status: int, titulo: str, detalhe: str, codigo: str, instancia: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": f"https://kixicapital.ao/erros/{codigo}",
            "title": titulo,
            "status": status,
            "detail": detalhe,
            "instance": instancia,
            "code": codigo,
        },
    )


def registar_handlers(app: FastAPI) -> None:
    @app.exception_handler(ErroNegocio)
    async def _negocio(request: Request, exc: ErroNegocio) -> JSONResponse:
        return _problema(exc.status, "Regra de negócio", exc.detalhe, exc.codigo, request.url.path)

    @app.exception_handler(NotImplementedError)
    async def _por_implementar(request: Request, exc: NotImplementedError) -> JSONResponse:
        return _problema(501, "Por implementar", str(exc) or "Endpoint ainda não implementado",
                         "por_implementar", request.url.path)
