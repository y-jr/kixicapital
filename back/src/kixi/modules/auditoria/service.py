"""Interface pública do módulo auditoria.

Registo só de acrescento de todas as ações (RF-BKO-06).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
