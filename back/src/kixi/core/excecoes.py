"""Exceções de negócio, sem dependências de framework (podem ser usadas em `domain.py`)."""


class ErroNegocio(Exception):
    """Erro de regra de negócio, devolvido ao cliente com um código estável."""

    def __init__(
        self,
        codigo: str,
        detalhe: str,
        status: int = 422,
        cabecalhos: dict[str, str] | None = None,
        extra: dict[str, object] | None = None,
    ) -> None:
        super().__init__(detalhe)
        self.codigo = codigo
        self.detalhe = detalhe
        self.status = status
        self.cabecalhos = cabecalhos or {}
        # Campos extra no problem+json (ex.: os valores do erro de capacidade, ecrã 17).
        self.extra = extra or {}
