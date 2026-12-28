"""Cache local em disco para as consultas de enriquecimento online.

- um arquivo JSON por chave em ``data/cache/enrichment``;
- TTL configurável (padrão 7 dias) — consultas antigas são ignoradas;
- nunca lança exceção: falha de cache é tratada como "sem cache".
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_TTL_DAYS = 7


class EnrichmentCache:
    """Cache JSON em disco com expiração por idade."""

    def __init__(self, directory: Path | None = None,
                 ttl_days: int = DEFAULT_TTL_DAYS):
        if directory is None:
            from ...core.paths import cache_dir

            directory = cache_dir() / "enrichment"
        self.directory = Path(directory)
        self.ttl_seconds = max(1, ttl_days) * 86_400
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.exception("Não foi possível criar o cache de enriquecimento")

    # ------------------------------------------------------------ API

    def get(self, key: str) -> dict | None:
        """Dados em cache ou ``None`` (ausente/expirado/corrompido)."""
        path = self._path(key)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            stored_at = float(payload.get("stored_at", 0))
            if time.time() - stored_at > self.ttl_seconds:
                return None
            data = payload.get("data")
            return data if isinstance(data, dict) else None
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            logger.warning("Cache inválido ignorado: %s", path.name)
            return None

    def set(self, key: str, data: dict) -> None:
        """Grava os dados (falhas são registradas e ignoradas)."""
        path = self._path(key)
        payload = {"stored_at": time.time(), "data": data}
        try:
            path.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError):
            logger.exception("Não foi possível gravar o cache %s", path.name)

    def clear(self) -> int:
        """Remove todos os itens; retorna quantos arquivos apagou."""
        removed = 0
        try:
            for path in self.directory.glob("*.json"):
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    continue
        except OSError:
            logger.exception("Falha ao limpar o cache de enriquecimento")
        return removed

    def count(self) -> int:
        try:
            return sum(1 for _ in self.directory.glob("*.json"))
        except OSError:
            return 0

    # ------------------------------------------------------------ apoio

    def _path(self, key: str) -> Path:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()  # noqa: S324
        return self.directory / f"{digest}.json"
