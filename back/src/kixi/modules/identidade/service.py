"""Interface pública do módulo identidade.

Registo, login, 2FA, sessões e papéis (RF-AUT, RF-BKO-07).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
