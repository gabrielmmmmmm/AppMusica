"""Consultas agregadas do dashboard (estatísticas e gráficos).

Todas as consultas são agregações no próprio SQLite — nada é carregado
inteiramente na memória Python.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..database.models import (
    Album,
    Artist,
    CD,
    Genre,
    HardDrive,
    Song,
)


class StatsRepository:
    """Estatísticas da coleção para o dashboard."""

    def __init__(self, session: Session):
        self.session = session

    # ------------------------------------------------------------ cartões

    def overview(self) -> dict[str, int]:
        """Totais gerais da coleção."""
        def count(model, *where) -> int:
            stmt = select(func.count()).select_from(model)
            for condition in where:
                stmt = stmt.where(condition)
            return int(self.session.execute(stmt).scalar() or 0)

        songs_total = count(Song)
        physical = count(Song, Song.media_type == "PHYSICAL")
        now = datetime.now(timezone.utc)
        recent_cutoff = now - timedelta(days=30)
        recent = self.session.execute(
            select(func.count())
            .select_from(Song)
            .where(Song.created_at >= recent_cutoff)
        ).scalar()

        return {
            "songs": songs_total,
            "artists": count(Artist),
            "albums": count(Album),
            "cds": count(CD),
            "hard_drives": count(HardDrive),
            "genres": count(Genre),
            "digital": songs_total - physical,
            "physical": physical,
            "recent": int(recent or 0),
        }

    # ------------------------------------------------------------ gráficos

    def songs_by_genre(self, limit: int = 8) -> list[tuple[str, int]]:
        """Distribuição de músicas por gênero (sem gênero = 'Não definido')."""
        label = func.coalesce(Genre.name, "Não definido")
        stmt = (
            select(label, func.count(Song.id))
            .outerjoin(Genre, Song.genre_id == Genre.id)
            .group_by(label)
            .order_by(func.count(Song.id).desc())
            .limit(limit)
        )
        return [(str(name), int(total)) for name, total in self.session.execute(stmt)]

    def top_artists(self, limit: int = 8) -> list[tuple[str, int]]:
        """Artistas com maior quantidade de músicas."""
        stmt = (
            select(Artist.name, func.count(Song.id))
            .join(Song, Song.artist_id == Artist.id)
            .group_by(Artist.id, Artist.name)
            .order_by(func.count(Song.id).desc())
            .limit(limit)
        )
        return [(str(name), int(total)) for name, total in self.session.execute(stmt)]

    def albums_by_decade(self) -> list[tuple[str, int]]:
        """Distribuição de álbuns por década (ano = 'Sem ano' quando nulo)."""
        year = Album.release_year
        decade = case(
            (year.is_(None), "Sem ano"),
            (year < 1960, "Antes de 1960"),
            (year < 1970, "1960s"),
            (year < 1980, "1970s"),
            (year < 1990, "1980s"),
            (year < 2000, "1990s"),
            (year < 2010, "2000s"),
            (year < 2020, "2010s"),
            else_="2020s",
        )
        stmt = (
            select(decade, func.count(Album.id))
            .group_by(decade)
            .order_by(decade)
        )
        return [(str(label), int(total)) for label, total in self.session.execute(stmt)]

    def media_distribution(self) -> list[tuple[str, int]]:
        """Músicas por tipo de mídia: CDs (físico) vs HD (digital)."""
        stmt = (
            select(Song.media_type, func.count(Song.id))
            .group_by(Song.media_type)
        )
        labels = {"PHYSICAL": "CDs / física", "DIGITAL": "HD / digital"}
        result = []
        for media_type, total in self.session.execute(stmt):
            # a coluna Enum pode devolver o membro do Enum ou o valor bruto
            key = getattr(media_type, "value", media_type)
            result.append((labels.get(str(key), str(key)), int(total)))
        return result

    def songs_by_format(self, limit: int = 8) -> list[tuple[str, int]]:
        """Quantidade de músicas por formato de arquivo."""
        stmt = (
            select(func.coalesce(Song.format, "Não definido"), func.count(Song.id))
            .group_by(Song.format)
            .order_by(func.count(Song.id).desc())
            .limit(limit)
        )
        return [(str(name), int(total)) for name, total in self.session.execute(stmt)]

    def recent_albums(self, limit: int = 12) -> list[Album]:
        """Álbuns cadastrados recentemente (com capa quando disponível)."""
        from sqlalchemy.orm import joinedload

        stmt = (
            select(Album)
            .options(joinedload(Album.artist))
            .order_by(Album.created_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def favorites_count(self) -> int:
        stmt = select(func.count()).select_from(Song).where(Song.favorite.is_(True))
        return int(self.session.execute(stmt).scalar() or 0)
