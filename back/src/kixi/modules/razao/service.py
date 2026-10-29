"""Interface pública do módulo razao.

Contas, transações de dupla entrada, saldos e balancete (RF-RAZ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
