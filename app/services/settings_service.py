"""Serviço de configurações do usuário (tabela ``settings``).

- leitura com fallback para ``DEFAULT_SETTINGS`` (``app.core.config``);
- escrita imediata (transação curta);
- cache em memória para leituras repetidas (invalidado ao gravar).
"""

from __future__ import annotations

import logging
from typing import Any

from ..database.connection import session_scope
from ..database.models import Setting

logger = logging.getLogger(__name__)


class SettingsService:
    """Lê e grava as configurações do aplicativo."""

    def __init__(self) -> None:
        self._cache: dict[str, Any] | None = None

    # ------------------------------------------------------------ leitura

    def get(self, key: str, default: Any = None) -> Any:
        """Valor da configuração (fallback: default → DEFAULT_SETTINGS)."""
        all_settings = self.all()
        if key in all_settings:
            return all_settings[key]
        if default is not None:
            return default
        from ..core import config as app_config

        return app_config.DEFAULT_SETTINGS.get(key)

    def all(self) -> dict[str, Any]:
        """Todas as configurações (padrão + personalizadas)."""
        if self._cache is not None:
            return dict(self._cache)
        from ..core import config as app_config

        merged: dict[str, Any] = dict(app_config.DEFAULT_SETTINGS)
        try:
            with session_scope() as session:
                for row in session.query(Setting).all():
                    merged[row.key] = row.value
        except Exception:
            logger.exception("Falha ao ler configurações do banco")
        self._cache = dict(merged)
        return merged

    # ------------------------------------------------------------ escrita

    def set(self, key: str, value: Any) -> None:
        """Grava uma configuração (upsert) e atualiza o cache."""
        with session_scope() as session:
            row = session.get(Setting, key)
            if row is None:
                session.add(Setting(key=key, value=value))
            else:
                row.value = value
        if self._cache is not None:
            self._cache[key] = value
        logger.debug("Configuração salva: %s = %r", key, value)

    def update(self, values: dict[str, Any]) -> None:
        """Grava várias configurações de uma vez."""
        with session_scope() as session:
            for key, value in values.items():
                row = session.get(Setting, key)
                if row is None:
                    session.add(Setting(key=key, value=value))
                else:
                    row.value = value
        if self._cache is not None:
            self._cache.update(values)
        logger.debug("Configurações salvas: %s", list(values))

    def reset(self, key: str) -> None:
        """Remove a personalização, voltando ao valor padrão."""
        with session_scope() as session:
            row = session.get(Setting, key)
            if row is not None:
                session.delete(row)
        if self._cache is not None:
            self._cache.pop(key, None)

    def invalidate_cache(self) -> None:
        self._cache = None
