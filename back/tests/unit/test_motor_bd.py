"""Motores de BD sem parâmetros nas exceções (revisão de segurança pós-S6, M2.2; RNF-13)."""

from pathlib import Path

from kixi.core import db

SRC = Path(__file__).resolve().parents[2] / "src"


def test_motor_da_app_esconde_os_parametros() -> None:
    assert db.engine.sync_engine.hide_parameters is True
    motor = db.criar_motor("postgresql+asyncpg://x:y@localhost/z")
    assert motor.sync_engine.hide_parameters is True


def test_todos_os_motores_passam_pelo_criar_motor() -> None:
    """Um `create_async_engine`/`create_engine` fora do `core/db.py` (backend ou gateway)
    escaparia ao `hide_parameters`."""
    fora = [
        str(f.relative_to(SRC))
        for f in SRC.rglob("*.py")
        if f.name != "db.py" or f.parent.name != "core"
        if "create_async_engine(" in (t := f.read_text(encoding="utf-8")) or "create_engine(" in t
    ]
    assert fora == []
