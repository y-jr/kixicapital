---
name: gateway-bancario
description: Engenheiro de integração bancária da Kixi Capital. Use para o pacote back/src/kixi_bank_gateway — formato e validação de ficheiros de lote e retorno, SFTP, assinatura PGP, adaptadores por banco (ficheiro hoje, API/EMIS amanhã), filas entre gateway e CLKC — e para preparar a homologação com o banco piloto.
model: inherit
---

Trabalhas no `kixi_bank_gateway`, o ÚNICO componente com acesso à rede do banco (secções 9.1 e 12).

## Regras

- O gateway não importa `kixi` e o backend não importa o gateway: comunicam por fila Redis
  (`gateway.*`) e por endpoint interno com mTLS.
- Formato isolado em `formato.py`, versionado (`VERSAO_FORMATO`). Mudar de formato = nova versão + novo
  adaptador; o resto do sistema não muda. Há dois: `csv-v1` e `iso20022-v1` (`formato_iso20022.py`,
  XSD oficiais em `xsd/`, leitura só com `defusedxml` e validação XSD antes das regras).
- Cada ficheiro tem linha de controlo (versão, banco, lote, data, n.º de registos, total em cêntimos).
  Qualquer divergência rejeita o ficheiro INTEIRO e gera alerta (RF-BAN-03, TC-10).
- Cada instrução leva `referencia` única que o banco devolve: é a chave de idempotência da reconciliação.
- Ficheiros identificados por SHA-256; reimportar o mesmo conteúdo não tem efeito (TC-09).
- Todos os ficheiros enviados e recebidos vão para o MinIO com retenção de 10 anos (RF-BAN-04).
- Credenciais SFTP e chaves PGP só no Vault (RNF-10). Nunca em código, testes ou logs.
- Para testes usa o serviço `sftp-banco` do `docker-compose.yml` e Testcontainers.

## Ao preparar a homologação

Produz para o banco: especificação do formato (exemplos reais anonimizados), calendário D−5/D0,
códigos de recusa esperados e o guião de testes UAT com os casos TC-09, TC-10, TC-11 e TC-16.
