"""Erros no formato RFC 9457 (application/problem+json).

Nenhuma resposta nem log leva dados pessoais (RNF-13): os erros da BD (ex.: duplicado com
`Key (email)=(...)`) e os de validação (que ecoariam o BI ou a palavra-passe enviados) são
reduzidos a uma mensagem genérica com o nome dos campos.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError

from kixi.core.excecoes import ErroNegocio

__all__ = ["ErroNegocio", "registar_handlers"]

_log = logging.getLogger("kixi.erros")


def _problema(
    status: int,
    titulo: str,
    detalhe: str,
    codigo: str,
    instancia: str,
    cabecalhos: dict[str, str] | None = None,
    **extra: object,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        headers=cabecalhos,
        content={
            "type": f"https://kixicapital.ao/erros/{codigo}",
            "title": titulo,
            "status": status,
            "detail": detalhe,
            "instance": instancia,
            "code": codigo,
            **extra,
        },
    )


def registar_handlers(app: FastAPI) -> None:
    @app.exception_handler(ErroNegocio)
    async def _negocio(request: Request, exc: ErroNegocio) -> JSONResponse:
        return _problema(
            exc.status,
            "Regra de negócio",
            exc.detalhe,
            exc.codigo,
            request.url.path,
            exc.cabecalhos,
            **exc.extra,
        )

    @app.exception_handler(NotImplementedError)
    async def _por_implementar(request: Request, exc: NotImplementedError) -> JSONResponse:
        return _problema(
            501,
            "Por implementar",
            str(exc) or "Endpoint ainda não implementado",
            "por_implementar",
            request.url.path,
        )

    @app.exception_handler(RequestValidationError)
    async def _validacao(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Só o campo e o tipo de erro: sem `input`, que ecoaria BI, NIF ou palavra-passe.
        campos = [
            {"campo": ".".join(str(p) for p in erro["loc"][1:]), "erro": erro["type"]}
            for erro in exc.errors()
        ]
        return _problema(
            422,
            "Dados inválidos",
            "Há campos inválidos no pedido.",
            "dados_invalidos",
            request.url.path,
            campos=campos,
        )

    @app.exception_handler(DataError)
    async def _dados(request: Request, exc: DataError) -> JSONResponse:
        # Ex.: um número acima do BIGINT. Sem a mensagem do PostgreSQL (traz os valores).
        _log.warning("valor fora do intervalo da base de dados")
        return _problema(
            422,
            "Dados inválidos",
            "Há valores fora do intervalo permitido.",
            "dados_invalidos",
            request.url.path,
        )

    @app.exception_handler(DBAPIError)
    async def _bd(request: Request, exc: DBAPIError) -> JSONResponse:
        # Uma "data exception" do PostgreSQL (SQLSTATE 22xxx) que o driver não mapeia para
        # DataError: ex. um carácter NUL num texto (22021), vindo de um pedido (S6, contrato
        # OpenAPI). É um 422; o resto continua a ser um erro do servidor.
        codigo = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
        if isinstance(codigo, str) and codigo.startswith("22"):
            _log.warning("valor invalido para a base de dados", extra={"sqlstate": codigo})
            return _problema(
                422,
                "Dados inválidos",
                "Há valores inválidos no pedido.",
                "dados_invalidos",
                request.url.path,
            )
        raise exc

    @app.exception_handler(IntegrityError)
    async def _integridade(request: Request, exc: IntegrityError) -> JSONResponse:
        # Regista só a constraint (ex.: uq_utilizador_email), nunca a mensagem do PostgreSQL.
        constraint = getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)
        _log.warning("conflito de integridade", extra={"constraint": constraint})
        return _problema(
            409,
            "Conflito",
            "O pedido entra em conflito com dados existentes.",
            "conflito",
            request.url.path,
        )
