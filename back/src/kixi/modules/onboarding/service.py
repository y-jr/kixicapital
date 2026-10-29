"""Interface pública do módulo onboarding.

Pedidos de validação bancária e salário validado (RF-ONB).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
