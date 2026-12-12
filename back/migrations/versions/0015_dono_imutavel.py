"""Dono imutável das contas bancárias e dos dispositivos (revisão de segurança pós-S6, B9).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-03

O dado associado da cifra por campo (`core/cifra.py`, formato 2) prende o cifrado à linha,
mas não ao dono da linha: com UPDATE na tabela (o kixi_app, numa SQLi ou RCE), mudar o
`utilizador_id` de uma conta ou de um dispositivo levava o número de conta ou o token de push
de uma pessoa para outra, e continuava a decifrar. Nenhum fluxo legítimo muda estas colunas
(só se apaga a linha e cria outra), por isso passam a imutáveis por trigger:

- `conta_bancaria`: `id`, `utilizador_id`, `banco_id`, `numero_hash` (o `numero_cifrado`
  continua a poder ser reescrito pelo `recifrar-campos`; com o AAD, só decifra nesta linha);
- `dispositivo`: `id`, `utilizador_id`, `token_hash`.

ENABLE ALWAYS, como os outros triggers de imutabilidade (ver 0002). DELETE continua permitido.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"

# tabela -> (função, trigger, colunas imutáveis)
_IMUTAVEIS = {
    "conta_bancaria": (
        "conta_bancaria_dono_imutavel",
        "trg_conta_bancaria_dono",
        ("id", "utilizador_id", "banco_id", "numero_hash"),
    ),
    "dispositivo": (
        "dispositivo_dono_imutavel",
        "trg_dispositivo_dono",
        ("id", "utilizador_id", "token_hash"),
    ),
}


def upgrade() -> None:
    for tabela, (funcao, trigger, colunas) in _IMUTAVEIS.items():
        novas = ", ".join(f"NEW.{c}" for c in colunas)
        velhas = ", ".join(f"OLD.{c}" for c in colunas)
        op.execute(f"""
            CREATE FUNCTION {funcao}() RETURNS trigger {_CABECALHO}
            BEGIN
                IF ({novas}) IS DISTINCT FROM ({velhas}) THEN
                    RAISE EXCEPTION '% %: o dono e o identificador são imutáveis',
                        TG_TABLE_NAME, OLD.id
                        USING ERRCODE = 'integrity_constraint_violation';
                END IF;
                RETURN NEW;
            END $$
        """)
        op.execute(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE ON {tabela}"
            f" FOR EACH ROW EXECUTE FUNCTION {funcao}()"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {trigger}")
        op.execute(f"REVOKE ALL ON FUNCTION {funcao}() FROM PUBLIC")


def downgrade() -> None:
    for tabela, (funcao, trigger, _colunas) in _IMUTAVEIS.items():
        op.execute(f"DROP TRIGGER {trigger} ON {tabela}")
        op.execute(f"DROP FUNCTION {funcao}()")
