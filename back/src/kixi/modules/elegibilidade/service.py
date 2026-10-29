"""Interface pública do módulo elegibilidade.

Compromisso global, reservas de capacidade e limites por nível (RF-CAN-02/03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
