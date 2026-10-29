"""Interface pública do módulo candidaturas.

Candidaturas, preferências, mandato e ordem de recebimento (RF-CAN, RF-ORD).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""
