"""M2.2 (revisão de segurança pós-S6): uma exceção do SQLAlchemy não leva os valores do
pedido (nome, telefone, e-mail, cifrados) para os logs."""

import logging
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kixi.core.db import criar_motor

pytestmark = pytest.mark.integration


async def test_erro_da_bd_sem_parametros(url_bd: str, caplog: pytest.LogCaptureFixture) -> None:
    motor = criar_motor(url_bd)
    telefone = "+244923" + uuid.uuid4().hex[:6]
    try:
        with pytest.raises(DBAPIError) as erro:
            async with motor.begin() as conn:
                await conn.execute(
                    text("INSERT INTO banco (id, codigo, nome) VALUES (:id, :c, :n)"),
                    {"id": "nao-e-uuid", "c": telefone, "n": "maria@exemplo.ao"},
                )
    finally:
        await motor.dispose()
    logging.getLogger("kixi.teste").exception("falhou", exc_info=erro.value)
    for texto in (str(erro.value), caplog.text):
        assert telefone not in texto and "maria@exemplo.ao" not in texto
    assert "hide_parameters" in str(erro.value)
