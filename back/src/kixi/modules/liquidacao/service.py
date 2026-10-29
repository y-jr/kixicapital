"""Interface pública do módulo liquidacao.

CLKC: calendário, lotes, reconciliação, exceções e pagamentos (RF-LIQ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
