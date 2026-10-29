# Migrações

A primeira migração (`alembic revision --autogenerate -m "esquema inicial"`) deve acrescentar à mão,
com `op.execute`:

1. Trigger que recusa `UPDATE` e `DELETE` em `transacao_razao`, `lancamento` e `auditoria` (RF-RAZ-02, TC-13).
2. Constraint trigger `DEFERRABLE INITIALLY DEFERRED` que verifica, no commit, que os lançamentos de cada
   transação somam zero (RF-RAZ-01).
3. Contas fixas do razão: `flg_custodia`, `receita_comissoes`, `receita_taxa_anual`, `operacional_kixi`.
