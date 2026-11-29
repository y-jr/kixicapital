"""Configuração comum dos testes: ambiente de desenvolvimento (chaves derivadas, Mailpit).

O KIXI_AMBIENTE é obrigatório na app (sem valor por omissão); nos testes fixa-se aqui,
antes de qualquer `import kixi...`.
"""

import os

os.environ.setdefault("KIXI_AMBIENTE", "dev")
