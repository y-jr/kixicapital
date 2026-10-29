"""Interface pública do módulo notificacoes.

Modelos e envio por SMS, e-mail e push (RF-NOT).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
