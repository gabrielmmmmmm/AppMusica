"""Consultas de apoio (combos/autocomplete): artistas, álbuns, gêneros, CDs, HDs.

Listas leves, ordenadas e sem paginação — alimentam filtros, formulários
e autocomplete.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database.models import Album, Artist, CD, Genre, HardDrive, Song


@dataclass(frozen=True)
class Option:
    """Item de combo (id + rótulo + dados auxiliares)."""

    id: int
    label: str
    extra: str | None = None  # ex.: ano do álbum, identificador do CD


@dataclass(frozen=True)
class ArtistCard:
    """Linha da visão de artistas (com contagens)."""

    id: int
    name: str
    photo_path: str | None
    favorite: bool
    song_count: int
    album_count: int
    country: str | None = None
    formation_year: int | None = None


@dataclass(frozen=True)
class GenreCard:
    """Linha da visão de gêneros (com contagem de músicas)."""

    id: int
    name: str
    song_count: int


@dataclass(frozen=True)
class AlbumCard:
    """Linha da visão de álbuns (com contagens)."""

    id: int
    title: str
    artist_id: int
    artist_name: str
    release_year: int | None
    cover_path: str | None
    favorite: bool
    song_count: int
    genre_name: str | None = None
    cd_identifier: str | None = None


class CatalogRepository:
    """Listas de referência para filtros e formulários."""

    def __init__(self, session: Session):
        self.session = session

    # ------------------------------------------------------------ artistas

    def artists(self) -> list[Option]:
        stmt = select(Artist).order_by(Artist.name)
        return [Option(a.id, a.name) for a in self.session.scalars(stmt)]

    def artist_song_counts(self) -> dict[int, int]:
        stmt = select(Song.artist_id, func.count(Song.id)).group_by(Song.artist_id)
        return {int(aid): int(total) for aid, total in self.session.execute(stmt)}

    def find_artist(self, name: str) -> Artist | None:
        """Busca artista por nome (sem acento/caixa, para autocompletar)."""
        from ..database.connection import norm_lower

        stmt = select(Artist).where(
            func.normlower(Artist.name) == norm_lower(name)
        )
        return self.session.scalars(stmt).first()

    def artist_cards(self, text: str = "") -> list[ArtistCard]:
        """Visão de artistas com contagens de músicas/álbuns (paginação da UI)."""
        from ..database.connection import norm_lower

        song_counts = (
            select(Song.artist_id.label("aid"), func.count(Song.id).label("cnt"))
            .group_by(Song.artist_id)
            .subquery()
        )
        album_counts = (
            select(Album.artist_id.label("aid"), func.count(Album.id).label("cnt"))
            .group_by(Album.artist_id)
            .subquery()
        )
        stmt = (
            select(
                Artist,
                func.coalesce(song_counts.c.cnt, 0),
                func.coalesce(album_counts.c.cnt, 0),
            )
            .outerjoin(song_counts, song_counts.c.aid == Artist.id)
            .outerjoin(album_counts, album_counts.c.aid == Artist.id)
        )
        if text and text.strip():
            needle = f"%{norm_lower(text)}%"
            stmt = stmt.where(
                or_(
                    func.normlower(Artist.name).like(needle),
                    func.normlower(Artist.country).like(needle),
                    func.normlower(Artist.notes).like(needle),
                )
            )
        stmt = stmt.order_by(Artist.name)
        return [
            ArtistCard(
                id=artist.id,
                name=artist.name,
                photo_path=artist.photo_path,
                favorite=bool(artist.favorite),
                song_count=int(song_total),
                album_count=int(album_total),
                country=artist.country,
                formation_year=artist.formation_year,
            )
            for artist, song_total, album_total in self.session.execute(stmt)
        ]

    # ------------------------------------------------------------ álbuns

    def albums(self, artist_id: int | None = None) -> list[Option]:
        stmt = select(Album)
        if artist_id is not None:
            stmt = stmt.where(Album.artist_id == artist_id)
        stmt = stmt.order_by(Album.title)
        return [
            Option(a.id, a.title,
                   str(a.release_year) if a.release_year else None)
            for a in self.session.scalars(stmt)
        ]

    def find_album(self, artist_id: int, title: str) -> Album | None:
        from ..database.connection import norm_lower

        stmt = select(Album).where(
            Album.artist_id == artist_id,
            func.normlower(Album.title) == norm_lower(title),
        )
        return self.session.scalars(stmt).first()

    def album_cards(
        self, text: str = "", artist_id: int | None = None
    ) -> list[AlbumCard]:
        """Visão de álbuns com contagem de faixas (paginação da UI)."""
        from ..database.connection import norm_lower

        song_counts = (
            select(Song.album_id.label("alb"), func.count(Song.id).label("cnt"))
            .where(Song.album_id.is_not(None))
            .group_by(Song.album_id)
            .subquery()
        )
        stmt = (
            select(
                Album,
                Artist.name,
                Genre.name,
                CD.identifier,
                func.coalesce(song_counts.c.cnt, 0),
            )
            .join(Artist, Album.artist_id == Artist.id)
            .outerjoin(Genre, Album.genre_id == Genre.id)
            .outerjoin(CD, Album.cd_id == CD.id)
            .outerjoin(song_counts, song_counts.c.alb == Album.id)
        )
        conditions = []
        if artist_id is not None:
            conditions.append(Album.artist_id == artist_id)
        if text and text.strip():
            needle = f"%{norm_lower(text)}%"
            conditions.append(
                or_(
                    func.normlower(Album.title).like(needle),
                    func.normlower(Artist.name).like(needle),
                    func.normlower(Genre.name).like(needle),
                    func.normlower(Album.label).like(needle),
                )
            )
        if conditions:
            stmt = stmt.where(*conditions)
        stmt = stmt.order_by(Album.title)
        return [
            AlbumCard(
                id=album.id,
                title=album.title,
                artist_id=album.artist_id,
                artist_name=artist_name,
                release_year=album.release_year,
                cover_path=album.cover_path,
                favorite=bool(album.favorite),
                song_count=int(total),
                genre_name=genre_name,
                cd_identifier=cd_identifier,
            )
            for album, artist_name, genre_name, cd_identifier, total
            in self.session.execute(stmt)
        ]

    # ------------------------------------------------------------ gêneros

    def genres(self) -> list[Option]:
        stmt = select(Genre).order_by(Genre.name)
        return [Option(g.id, g.name) for g in self.session.scalars(stmt)]

    def find_genre(self, name: str) -> Genre | None:
        from ..database.connection import norm_lower

        stmt = select(Genre).where(func.normlower(Genre.name) == norm_lower(name))
        return self.session.scalars(stmt).first()

    def genre_cards(self, text: str = "") -> list[GenreCard]:
        """Gêneros com contagem de músicas (paginação da UI)."""
        from ..database.connection import norm_lower

        song_counts = (
            select(Song.genre_id.label("gid"), func.count(Song.id).label("cnt"))
            .where(Song.genre_id.is_not(None))
            .group_by(Song.genre_id)
            .subquery()
        )
        stmt = (
            select(Genre, func.coalesce(song_counts.c.cnt, 0))
            .outerjoin(song_counts, song_counts.c.gid == Genre.id)
        )
        if text and text.strip():
            stmt = stmt.where(
                func.normlower(Genre.name).like(f"%{norm_lower(text)}%")
            )
        stmt = stmt.order_by(Genre.name)
        return [
            GenreCard(id=genre.id, name=genre.name, song_count=int(total))
            for genre, total in self.session.execute(stmt)
        ]

    # ------------------------------------------------------------ CDs / HDs

    def cds(self) -> list[Option]:
        stmt = select(CD).order_by(CD.identifier)
        return [
            Option(c.id, f"{c.identifier} — {c.name}" if c.name else c.identifier)
            for c in self.session.scalars(stmt)
        ]

    def hard_drives(self) -> list[Option]:
        stmt = select(HardDrive).order_by(HardDrive.name)
        return [
            Option(h.id, f"{h.name} ({h.identifier})")
            for h in self.session.scalars(stmt)
        ]

    # ------------------------------------------------------------ formatação

    @staticmethod
    def album_label(album: Album) -> str:
        if album.release_year:
            return f"{album.title} ({album.release_year})"
        return album.title
