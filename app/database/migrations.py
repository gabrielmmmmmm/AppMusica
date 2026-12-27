"""Aplicação de migrações Alembic de dentro do aplicativo.

Fluxo na inicialização (``main.py``):
1. ``init_db()`` cria as tabelas de um banco novo e carimba a revisão;
2. ``upgrade_if_needed()`` aplica migrações pendentes, se houver.

O ``alembic.ini`` é localizado junto ao código (ou no bundle do
PyInstaller via ``sys._MEIPASS``); o banco é resolvido por
``app.core.paths`` — nunca por caminho fixo.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def _project_root() -> Path | None:
    """Diretório que contém ``alembic.ini`` (normal ou bundle PyInstaller)."""
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "alembic.ini")
    candidates.append(Path(__file__).resolve().parents[2] / "alembic.ini")
    for candidate in candidates:
        if candidate.exists():
            return candidate.parent
    return None


def _alembic_config():
    from alembic.config import Config

    root = _project_root()
    if root is None:
        raise FileNotFoundError("alembic.ini não encontrado")
    return Config(str(root / "alembic.ini"))


def head_revision() -> str | None:
    """Revisão mais recente disponível em ``alembic/versions``."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def current_revision() -> str | None:
    """Revisão atual registrada no banco (``alembic_version``)."""
    from sqlalchemy import inspect, text

    from ..database.connection import get_engine

    engine = get_engine()
    if not inspect(engine).has_table("alembic_version"):
        return None
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def upgrade_if_needed() -> bool:
    """Aplica ``alembic upgrade head`` se o banco estiver desatualizado.

    Retorna ``True`` se alguma migração foi aplicada.
    """
    head = head_revision()
    if head is None:
        return False
    current = current_revision()
    if current == head:
        return False

    from alembic import command

    # Evita que o fileConfig do Alembic substitua os handlers de log do app
    previous = os.environ.get("MCM_SKIP_ALEMBIC_LOGCONFIG")
    os.environ["MCM_SKIP_ALEMBIC_LOGCONFIG"] = "1"
    try:
        logger.info("Aplicando migrações: %s -> %s", current or "(novo)", head)
        command.upgrade(_alembic_config(), "head")
    finally:
        if previous is None:
            os.environ.pop("MCM_SKIP_ALEMBIC_LOGCONFIG", None)
        else:
            os.environ["MCM_SKIP_ALEMBIC_LOGCONFIG"] = previous
    logger.info("Banco atualizado para a revisão %s", head)
    return True
