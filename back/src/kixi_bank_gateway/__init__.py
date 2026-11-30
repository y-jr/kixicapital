"""kixi-bank-gateway: único componente com acesso à rede do banco (secções 9.1 e 12).

Corre numa VM/zona isolada. Recebe tarefas pela fila (Redis) e devolve resultados pela fila
(docs/contrato-fila-gateway.md). Não importa o pacote `kixi` e vice-versa.

    celery -A kixi_bank_gateway.worker worker -Q gateway -B -s /tmp/celerybeat-gateway -l info

Módulos:
    envelope   AES-256-GCM das mensagens da fila (AAD "<tarefa>|<id>")
    config     configuração só do ambiente (Vault); recusa chaves de exemplo fora de dev
    formato    interface `Formato` e o CSV v1 com cabeçalho e trailer (RF-BAN-03)
    pgp        assinatura e cifragem (RF-BAN-01, TC-10)
    adaptadores  SFTP com chave de host fixada, e em memória para os testes (RF-BAN-02)
    arquivo    MinIO/S3 com object lock COMPLIANCE de 10 anos (RF-BAN-04)
    servico    lógica de envio e de recolha de retornos, sem Celery
    worker     casca Celery
    simulador  banco simulado para dev e UAT interna
"""
