"""Registro de auditoria das operações importantes (tabela ``audit_logs``).

Registra: alterações, importações, exclusões, atualizações de metadados,
atualizações de capas, backups e restaurações.
"""

from __future__ import annotations

import logging
from typing import Any

from ..database.connection import session_scope
from ..database.models import AuditAction, AuditLog

logger = logging.getLogger(__name__)


def log_action(
    action: AuditAction | str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Grava uma linha de auditoria (nunca propaga erro ao chamador)."""
    if isinstance(action, str):
        action = AuditAction(action)
    try:
        with session_scope() as session:
            session.add(
                AuditLog(
                    action=action.value,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    details=details,
                )
            )
    except Exception:
        logger.exception("Falha ao registrar auditoria (%s)", action)


def recent_entries(limit: int = 200) -> list[AuditLog]:
    """Últimas operações registradas (para a página de histórico)."""
    from sqlalchemy import select

    from ..database.models import AuditLog as _AuditLog

    with session_scope() as session:
        stmt = (
            select(_AuditLog)
            .order_by(_AuditLog.created_at.desc())
            .limit(limit)
        )
        return list(session.scalars(stmt))


__all__ = ["log_action", "recent_entries"]
