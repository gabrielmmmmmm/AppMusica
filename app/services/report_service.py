"""Serviço de relatórios: consultas agregadas somente leitura.

Cada método devolve uma lista de ``(rótulo, valor)`` já ordenada, pronta
para exibição na página de Relatórios. Nada aqui altera dados.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import func, select

from ..database.connection import session_scope
from ..database.models import Album, Artist, CD, Genre, HardDrive, Song

logger = logging.getLogger(__name__)

# (chave, rótulo) dos relatórios disponíveis
REPORTS: list[tuple[str, str]] = [
    ("artist", "Músicas por artista"),
    ("genre", "Músicas por gênero"),
    ("year", "Músicas por ano de lançamento"),
    ("albums", "Álbuns por artista"),
    ("cd", "Músicas por CD"),
    ("drive", "Músicas por HD"),
]


class ReportService:
    """Agregações da coleção para os relatórios."""

    # ------------------------------------------------------------ indicadores

    def kpis(self) -> dict[str, object]:
        """Totais gerais exibidos nos cartões do topo."""
        with session_scope() as session:
            songs = session.scalar(select(func.count(Song.id))) or 0
            artists = session.scalar(select(func.count(Artist.id))) or 0
            albums = session.scalar(select(func.count(Album.id))) or 0
            genres = session.scalar(select(func.count(Genre.id))) or 0
            cds = session.scalar(select(func.count(CD.id))) or 0
            drives = session.scalar(select(func.count(HardDrive.id))) or 0
            duration = session.scalar(
                select(func.coalesce(func.sum(Song.duration_seconds), 0))
            ) or 0
            favorites = session.scalar(
                select(func.count(Song.id)).where(Song.favorite.is_(True))
            ) or 0

        total = timedelta(seconds=int(duration))
        days = total.days
        hours = total.seconds // 3600
        minutes = (total.seconds % 3600) // 60
        if days:
            duration_text = f"{days}d {hours}h"
        elif hours:
            duration_text = f"{hours}h {minutes:02d}min"
        else:
            duration_text = f"{minutes}min"

        return {
            "songs": songs,
            "artists": artists,
            "albums": albums,
            "genres": genres,
            "cds": cds,
            "hard_drives": drives,
            "favorites": favorites,
            "duration_text": duration_text,
        }

    # ------------------------------------------------------------ relatórios

    def rows(self, report_key: str) -> list[tuple[str, int]]:
        """Linhas do relatório escolhido (rótulo, valor)."""
        with session_scope() as session:
            if report_key == "artist":
                return self._by_artist(session)
            if report_key == "genre":
                return self._by_genre(session)
            if report_key == "year":
                return self._by_year(session)
            if report_key == "albums":
                return self._albums_by_artist(session)
            if report_key == "cd":
                return self._by_cd(session)
            if report_key == "drive":
                return self._by_drive(session)
        logger.warning("Relatório desconhecido: %s", report_key)
        return []

    @staticmethod
    def _by_artist(session) -> list[tuple[str, int]]:
        stmt = (
            select(Artist.name, func.count(Song.id))
            .join(Song, Song.artist_id == Artist.id)
            .group_by(Artist.id, Artist.name)
            .order_by(func.count(Song.id).desc(), Artist.name)
        )
        return [(name, int(count)) for name, count in session.execute(stmt)]

    @staticmethod
    def _by_genre(session) -> list[tuple[str, int]]:
        stmt = (
            select(Genre.name, func.count(Song.id))
            .join(Song, Song.genre_id == Genre.id)
            .group_by(Genre.id, Genre.name)
            .order_by(func.count(Song.id).desc(), Genre.name)
        )
        rows = [(name, int(count)) for name, count in session.execute(stmt)]
        orphans = session.scalar(
            select(func.count(Song.id)).where(Song.genre_id.is_(None))
        ) or 0
        if orphans:
            rows.append(("Sem gênero", int(orphans)))
        return rows

    @staticmethod
    def _by_year(session) -> list[tuple[str, int]]:
        stmt = (
            select(Song.year, func.count(Song.id))
            .group_by(Song.year)
            .order_by(Song.year.asc())
        )
        rows = []
        for year, count in session.execute(stmt):
            label = str(year) if year else "Sem ano"
            rows.append((label, int(count)))
        return rows

    @staticmethod
    def _albums_by_artist(session) -> list[tuple[str, int]]:
        stmt = (
            select(Artist.name, func.count(Album.id))
            .join(Album, Album.artist_id == Artist.id)
            .group_by(Artist.id, Artist.name)
            .order_by(func.count(Album.id).desc(), Artist.name)
        )
        return [(name, int(count)) for name, count in session.execute(stmt)]

    @staticmethod
    def _by_cd(session) -> list[tuple[str, int]]:
        stmt = (
            select(CD.identifier, func.count(Song.id))
            .join(Song, Song.cd_id == CD.id)
            .group_by(CD.id, CD.identifier)
            .order_by(func.count(Song.id).desc(), CD.identifier)
        )
        rows = [(identifier, int(count))
                for identifier, count in session.execute(stmt)]
        orphans = session.scalar(
            select(func.count(Song.id)).where(Song.cd_id.is_(None))
        ) or 0
        if orphans:
            rows.append(("Fora de CD", int(orphans)))
        return rows

    @staticmethod
    def _by_drive(session) -> list[tuple[str, int]]:
        stmt = (
            select(HardDrive.name, func.count(Song.id))
            .join(Song, Song.hard_drive_id == HardDrive.id)
            .group_by(HardDrive.id, HardDrive.name)
            .order_by(func.count(Song.id).desc(), HardDrive.name)
        )
        rows = [(name, int(count)) for name, count in session.execute(stmt)]
        orphans = session.scalar(
            select(func.count(Song.id)).where(Song.hard_drive_id.is_(None))
        ) or 0
        if orphans:
            rows.append(("Sem HD vinculado", int(orphans)))
        return rows
