# XSD oficiais da ISO 20022 (formato `iso20022-v1`)

Descarregados a 19/12/2026 do catálogo da ISO 20022 (`https://www.iso20022.org/sites/default/files/documents/messages/<área>/schemas/<mensagem>.xsd`),
sem alterações. Não importam outros ficheiros. A ISO não publica SHA-256: os valores abaixo fixam
a cópia descarregada nesse dia, e o `.gitattributes` guarda-a byte a byte para não mudarem.

| Ficheiro | Uso | SHA-256 |
| --- | --- | --- |
| `pain.008.001.08.xsd` | Lote de débitos (contribuições, taxa anual) | `7edf4e4ce34c47a5567af6a327e22af4ed4007f715822af9f353c94ecc10f5ba` |
| `pain.001.001.09.xsd` | Lote de créditos (pagamentos, comissões, receita) | `de038b373e47b0077b1832ddd81f4b2f1eb25d35721f62da1e38b7f5a09fda24` |
| `pain.002.001.10.xsd` | Retorno: estado de cada instrução | `2f9f8d0e9891fa9f31ccf0576397afe501614384d688ae6e43ba694b3d24b0cf` |
| `camt.053.001.08.xsd` | Extrato da conta FLG | `338e9cb0c9989b5181802a7b773eece070d6815fc9d6483ac0579117bc24ccba` |

As versões são as mais usadas hoje (as do SEPA e do CBPR+ desde 2019). **A confirmar com o banco
piloto** (questão 2 da secção 16): se pedir outras, acrescentam-se os XSD respetivos e muda-se o
namespace em `formato_iso20022.py`; a montagem dos ficheiros é a mesma.

`test_xsd_sem_alteracoes` (em `tests/unit/test_gateway_iso20022.py`) confirma estes SHA-256.
