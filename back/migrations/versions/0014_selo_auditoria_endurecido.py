"""Selagem da auditoria endurecida (revisão de segurança pós-S6: M2, I1).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-03

- M2 (a): `kixi_auditoria_selo_encadear` passa a validar o selo contra os dados reais, e
  não só contra o selo anterior. Antes, quem tivesse INSERT em `auditoria_selo` (o kixi_app,
  com uma RCE ou SQLi) podia inserir um selo seguinte "válido" com `id_fim` no fim do
  espaço dos UUID: o trigger aceitava e a selagem parava para sempre, sem erro. Agora:
    * `id_inicio` é o primeiro id da `auditoria` depois do `id_fim` do selo anterior;
    * `id_fim` existe na `auditoria`;
    * `n_linhas` é o número de linhas do intervalo (anterior, `id_fim`].
  Não há intervalos vazios nem fora do que existe. Passa a SECURITY DEFINER (lê a
  `auditoria` como dono, independentemente dos privilégios de quem insere). O HMAC
  continua a ser verificado só fora da BD (`verificar-auditoria`).
- M2 (b) e I1: `kixi_auditoria_transacoes_abertas()` (SECURITY DEFINER, do dono) devolve
  só o início da transação aberta mais antiga que já escreveu e se o dono vê todas as
  sessões. O papel da selagem (`kixi_selador`, permissoes.sql) recebe EXECUTE nesta função
  em vez de `pg_read_all_stats` (que também mostraria o texto das consultas). Para ver as
  sessões de todos os papéis (kixi_app, migrações), o dono precisa de
  `GRANT pg_read_all_stats TO kixi_owner` (superutilizador; tarefa de devops). Sem isso,
  `ve_todas` é false e só a margem protege (o job regista um aviso).
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_SP = "SET search_path = pg_catalog, public, pg_temp"

_ENCADEAR_0014 = f"""
CREATE OR REPLACE FUNCTION kixi_auditoria_selo_encadear() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $$
DECLARE
    v_ultimo auditoria_selo%ROWTYPE;
    v_depois uuid := '00000000-0000-0000-0000-000000000000';
    v_primeiro uuid;
    v_linhas bigint;
BEGIN
    SELECT * INTO v_ultimo FROM auditoria_selo ORDER BY numero DESC LIMIT 1;
    IF NOT FOUND THEN
        IF NEW.numero <> 1 OR NEW.hash_anterior <> decode(repeat('00', 32), 'hex') THEN
            RAISE EXCEPTION 'o primeiro selo tem o número 1 e o hash anterior a zeros'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    ELSIF NEW.numero <> v_ultimo.numero + 1
          OR NEW.hash_anterior <> v_ultimo.hash_encadeado THEN
        RAISE EXCEPTION 'o selo % não continua a cadeia (último: %)',
            NEW.numero, v_ultimo.numero
            USING ERRCODE = 'integrity_constraint_violation';
    ELSE
        v_depois := v_ultimo.id_fim;
    END IF;

    -- Contra os dados reais (M2): o intervalo começa na primeira linha por selar, acaba
    -- numa linha que existe e tem exatamente n_linhas.
    SELECT id INTO v_primeiro FROM auditoria WHERE id > v_depois ORDER BY id LIMIT 1;
    IF v_primeiro IS NULL OR NEW.id_inicio <> v_primeiro THEN
        RAISE EXCEPTION 'o selo % não começa na primeira linha por selar da cadeia',
            NEW.numero USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM auditoria WHERE id = NEW.id_fim) THEN
        RAISE EXCEPTION 'o selo % acaba num id que não existe na auditoria', NEW.numero
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    SELECT count(*) INTO v_linhas FROM auditoria WHERE id > v_depois AND id <= NEW.id_fim;
    IF v_linhas <> NEW.n_linhas THEN
        RAISE EXCEPTION 'o selo % diz % linhas; o intervalo tem %',
            NEW.numero, NEW.n_linhas, v_linhas
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    NEW.selado_em := now();
    RETURN NEW;
END $$
"""

# A da 0012, para o downgrade.
_ENCADEAR_0012 = f"""
CREATE OR REPLACE FUNCTION kixi_auditoria_selo_encadear() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER {_SP} AS $$
DECLARE
    v_ultimo auditoria_selo%ROWTYPE;
BEGIN
    SELECT * INTO v_ultimo FROM auditoria_selo ORDER BY numero DESC LIMIT 1;
    IF NOT FOUND THEN
        IF NEW.numero <> 1 OR NEW.hash_anterior <> decode(repeat('00', 32), 'hex') THEN
            RAISE EXCEPTION 'o primeiro selo tem o número 1 e o hash anterior a zeros'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    ELSIF NEW.numero <> v_ultimo.numero + 1
          OR NEW.hash_anterior <> v_ultimo.hash_encadeado
          OR NEW.id_inicio <= v_ultimo.id_fim THEN
        RAISE EXCEPTION 'o selo % não continua a cadeia (último: %)',
            NEW.numero, v_ultimo.numero
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    NEW.selado_em := now();
    RETURN NEW;
END $$
"""

_TRANSACOES_ABERTAS = f"""
CREATE FUNCTION kixi_auditoria_transacoes_abertas(
    OUT inicio_mais_antigo timestamptz, OUT ve_todas boolean
) LANGUAGE sql STABLE SECURITY DEFINER {_SP} AS $$
    SELECT (SELECT min(xact_start) FROM pg_stat_activity
             WHERE backend_xid IS NOT NULL AND pid <> pg_backend_pid()
               AND datname = current_database()),
           pg_has_role('pg_read_all_stats', 'USAGE')
           OR (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
$$
"""


def upgrade() -> None:
    op.execute(_ENCADEAR_0014)
    op.execute("REVOKE EXECUTE ON FUNCTION kixi_auditoria_selo_encadear() FROM PUBLIC")
    op.execute(_TRANSACOES_ABERTAS)
    op.execute("REVOKE EXECUTE ON FUNCTION kixi_auditoria_transacoes_abertas() FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION kixi_auditoria_transacoes_abertas()")
    op.execute(_ENCADEAR_0012)
