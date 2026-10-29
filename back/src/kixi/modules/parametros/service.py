"""Interface pública do módulo parametros.

Taxas, limites, prazos e feriados versionados (RF-BKO-03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
