"""Índice para a paginação do mercado (RNF-16).

`GET /kixikilas` pagina por keyset em (data_inicio, id) dentro do estado `publicada`.
Sem este índice, cada página ordena todas as kixikilas publicadas.

Criado com CONCURRENTLY: não bloqueia escritas na `kixikila` durante a criação.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_kixikila_estado_inicio_id "
            "ON kixikila (estado, data_inicio, id)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_kixikila_estado_inicio_id")
