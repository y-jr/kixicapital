"""Revisão de segurança das notificações (S5).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01

- M1: a auditoria da `notificacao` deixa de copiar os `parametros` (valores, datas, posição,
  `conta_id`, ligados ao participante): ficam `[omitido]`, como os dados pessoais. Assim a
  retenção de 12 meses apaga de facto. Ficam os ids, o evento, o canal e o estado. As linhas
  de auditoria anteriores a esta migração (só de dev) não se alteram: a `auditoria` é só de
  acrescento.
- B1: `dispositivo.sessao_familia_id`, a família de sessões em que o token foi registado. O
  logout, a deteção de reutilização e a recuperação da palavra-passe revogam a família e
  apagam os dispositivos dela.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _trigger_notificacao(argumentos: str) -> None:
    op.execute("DROP TRIGGER trg_notificacao_auditoria ON notificacao")
    op.execute(
        "CREATE TRIGGER trg_notificacao_auditoria AFTER INSERT OR UPDATE OR DELETE ON notificacao"
        f" FOR EACH ROW EXECUTE FUNCTION kixi_auditar({argumentos})"
    )
    op.execute("ALTER TABLE notificacao ENABLE ALWAYS TRIGGER trg_notificacao_auditoria")


def upgrade() -> None:
    _trigger_notificacao("'parametros'")
    op.add_column("dispositivo", sa.Column("sessao_familia_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_dispositivo_sessao_familia_id"),
        "dispositivo",
        ["sessao_familia_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_dispositivo_sessao_familia_id"), table_name="dispositivo")
    op.drop_column("dispositivo", "sessao_familia_id")
    _trigger_notificacao("")
