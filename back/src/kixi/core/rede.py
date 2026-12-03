"""IP do cliente para limites e bloqueios (RNF-09, RNF-13; revisão de segurança S6, M1).

Um atacante com IPv6 tem normalmente um /64 inteiro (2^64 endereços): contar por endereço
deixava-o fugir a qualquer limite. Por isso, nas chaves de limite e de bloqueio, um IPv6
conta pelo seu prefixo (/64 por omissão, `ParametrosAutenticacao.ip_prefixo_v6`); um IPv4,
ou um IPv4 dentro de IPv6 (`::ffff:a.b.c.d`), conta pelo endereço (/32).

A chave leva só o HMAC (RNF-13). A auditoria continua a guardar o IP completo
(`core/contexto.py`).
"""

import ipaddress

from kixi.core.cifra import hash_pesquisa
from kixi.core.contexto import contexto_atual

_SEM_IP = "?"


def normalizar_ip(ip: str | None, prefixo_v6: int) -> str:
    """O endereço IPv4 (também o mapeado em IPv6) ou a rede IPv6 do prefixo; `?` se não
    houver IP válido."""
    if not ip:
        return _SEM_IP
    try:
        endereco = ipaddress.ip_address(ip)
    except ValueError:
        return _SEM_IP
    if isinstance(endereco, ipaddress.IPv6Address):
        if endereco.ipv4_mapped is not None:
            return str(endereco.ipv4_mapped)
        prefixo = min(max(prefixo_v6, 0), 128)
        return str(ipaddress.IPv6Network((endereco, prefixo), strict=False))
    return str(endereco)


def chave_ip(ip: str | None, prefixo_v6: int) -> str:
    """O HMAC do IP normalizado, para entrar em chaves do Redis."""
    return hash_pesquisa(normalizar_ip(ip, prefixo_v6), "ip")[:32]


def chave_ip_do_pedido(prefixo_v6: int) -> str:
    """`chave_ip` do IP do pedido atual (contexto do middleware)."""
    contexto = contexto_atual()
    return chave_ip(contexto.ip if contexto else None, prefixo_v6)
