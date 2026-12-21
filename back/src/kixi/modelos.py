"""Importa todos os modelos para registar as tabelas em `Base.metadata` (usado pelo Alembic)."""

from kixi.core.db import Base
from kixi.modules.administracao import models as _administracao  # noqa: F401
from kixi.modules.auditoria import models as _auditoria  # noqa: F401
from kixi.modules.candidaturas import models as _candidaturas  # noqa: F401
from kixi.modules.faturacao import models as _faturacao  # noqa: F401
from kixi.modules.identidade import models as _identidade  # noqa: F401
from kixi.modules.liquidacao import models as _liquidacao  # noqa: F401
from kixi.modules.mercado import models as _mercado  # noqa: F401
from kixi.modules.notificacoes import models as _notificacoes  # noqa: F401
from kixi.modules.onboarding import models as _onboarding  # noqa: F401
from kixi.modules.parametros import models as _parametros  # noqa: F401
from kixi.modules.razao import models as _razao  # noqa: F401

metadata = Base.metadata
