"""kixi-bank-gateway: único componente com acesso à rede do banco (secção 9.1).

Corre numa VM/zona isolada. Recebe tarefas pela fila (Redis) e devolve resultados pela fila
e por um endpoint interno com mTLS. Não importa o pacote `kixi` e vice-versa.

    celery -A kixi_bank_gateway.worker worker -Q gateway -l info
"""
