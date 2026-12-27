"""Serviço de pesquisas: buscas salvas, histórico e sugestões.

- ``SavedSearch``: filtros combinados nomeados (carregáveis na biblioteca);
- ``SearchHistory``: últimas buscas executadas (sugestões com Ctrl+F);
- nunca apaga histórico automaticamente (limite é por consulta).
"""

from __future__ import annotations

import logging

from sqlalchemy import select

from ..database.connection import session_scope
from ..database.models import SavedSearch, SearchHistory
from ..repositories.song_repository import SongFilters

logger = logging.getLogger(__name__)

MAX_HISTORY = 100


class SearchService:
    """Buscas salvas + histórico de pesquisas."""

    # ------------------------------------------------------------ salvas

    def saved_searches(self) -> list[tuple[int, str, dict]]:
        """Lista ``(id, nome, filtros)`` das buscas salvas, por nome."""
        with session_scope() as session:
            stmt = select(SavedSearch).order_by(SavedSearch.name)
            return [
                (row.id, row.name, dict(row.query or {}))
                for row in session.scalars(stmt)
            ]

    def save_search(self, name: str, filters: SongFilters | dict) -> int:
        """Cria ou substitui uma busca salva com o mesmo nome."""
        name = name.strip()
        if not name:
            raise ValueError("Informe um nome para a busca salva.")
        data = filters.to_dict() if isinstance(filters, SongFilters) else dict(filters)
        with session_scope() as session:
            stmt = select(SavedSearch).where(SavedSearch.name == name)
            row = session.scalars(stmt).first()
            if row is None:
                row = SavedSearch(name=name, query=data)
                session.add(row)
            else:
                row.query = data
            session.flush()
            return row.id

    def delete_search(self, search_id: int) -> None:
        with session_scope() as session:
            row = session.get(SavedSearch, search_id)
            if row is not None:
                session.delete(row)

    # ------------------------------------------------------------ histórico

    def history(self, limit: int = 20) -> list[str]:
        """Últimas buscas executadas (mais recentes primeiro, sem duplicatas)."""
        with session_scope() as session:
            stmt = (
                select(SearchHistory)
                .order_by(SearchHistory.executed_at.desc())
                .limit(limit * 3)
            )
            seen: list[str] = []
            for row in session.scalars(stmt):
                text = row.query_text
                if text and text not in seen:
                    seen.append(text)
                if len(seen) >= limit:
                    break
            return seen

    def record(self, text: str) -> None:
        """Registra uma busca no histórico (idempotente para repetições)."""
        text = text.strip()
        if not text:
            return
        try:
            with session_scope() as session:
                last = session.scalars(
                    select(SearchHistory)
                    .order_by(SearchHistory.executed_at.desc())
                    .limit(1)
                ).first()
                if last is not None and last.query_text == text:
                    return
                session.add(SearchHistory(query_text=text[:500]))
                # mantém o histórico com tamanho controlado
                count = len(list(session.scalars(
                    select(SearchHistory.id).order_by(SearchHistory.executed_at.desc())
                )))
                if count > MAX_HISTORY:
                    ids = list(session.scalars(
                        select(SearchHistory.id)
                        .order_by(SearchHistory.executed_at.desc())
                        .offset(MAX_HISTORY)
                    ))
                    for old_id in ids:
                        old = session.get(SearchHistory, old_id)
                        if old is not None:
                            session.delete(old)
        except Exception:  # noqa: BLE001
            logger.debug("Não foi possível registrar histórico de busca")

    # ------------------------------------------------------------ fáceis

    @staticmethod
    def clear_history() -> int:
        """Limpa o histórico (ação explícita do usuário)."""
        with session_scope() as session:
            rows = list(session.scalars(select(SearchHistory)))
            total = len(rows)
            for row in rows:
                session.delete(row)
            return total
