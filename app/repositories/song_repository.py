"""Consultas da biblioteca de músicas (filtros combinados + paginação).

Projetado para coleções grandes:
- contagem e página executadas no SQLite (nada carregado por completo);
- ordenação por nome de campo amigável (``sort_field``);
- busca textual em todos os campos relevantes (case-insensitive).
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, joinedload

from ..database.models import Album, Artist, CD, Genre, HardDrive, Song

# mapa de ordenação: nome amigável -> expressão SQL
_SORT_FIELDS = {
    "title": Song.title,
    "artist": Artist.name,
    "album": Album.title,
    "genre": Genre.name,
    "year": Song.year,
    "track": Song.track_number,
    "duration": Song.duration_seconds,
    "format": Song.format,
    "bitrate": Song.bitrate,
    "media_type": Song.media_type,
    "composer": Song.composer,
    "created": Song.created_at,
    "favorite": Song.favorite,
    "cd": CD.identifier,
    "hard_drive": HardDrive.name,
    "location": Song.physical_location,
    "notes": Song.notes,
}


@dataclass
class SongFilters:
    """Filtros combinados da pesquisa (todas as condições são E)."""

    text: str = ""
    artist_id: int | None = None
    album_id: int | None = None
    genre_id: int | None = None
    cd_id: int | None = None
    hard_drive_id: int | None = None
    year: int | None = None
    media_type: str | None = None
    format: str | None = None
    favorite: bool | None = None
    sort_field: str = "title"
    sort_desc: bool = False
    offset: int = 0
    limit: int = 100

    def to_dict(self) -> dict:
        """Serializa para persistir pesquisas salvas (JSON)."""
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict) -> "SongFilters":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class SongRow:
    """Linha de exibição (dados planos, seguros fora da sessão)."""

    id: int
    title: str
    artist_id: int
    artist_name: str
    album_id: int | None = None
    album_title: str | None = None
    genre_id: int | None = None
    genre_name: str | None = None
    cd_id: int | None = None
    cd_identifier: str | None = None
    hard_drive_id: int | None = None
    hard_drive_name: str | None = None
    track_number: int | None = None
    year: int | None = None
    composer: str | None = None
    duration_seconds: int | None = None
    format: str | None = None
    bitrate: int | None = None
    media_type: str = "DIGITAL"
    file_path: str | None = None
    physical_location: str | None = None
    notes: str | None = None
    favorite: bool = False
    cover_path: str | None = None
    created_at: datetime | None = None


def _row_from_song(song: Song) -> SongRow:
    return SongRow(
        id=song.id,
        title=song.title,
        artist_id=song.artist_id,
        artist_name=song.artist.name if song.artist else "—",
        album_id=song.album_id,
        album_title=song.album.title if song.album else None,
        genre_id=song.genre_id,
        genre_name=song.genre.name if song.genre else None,
        cd_id=song.cd_id,
        cd_identifier=song.cd.identifier if song.cd else None,
        hard_drive_id=song.hard_drive_id,
        hard_drive_name=song.hard_drive.name if song.hard_drive else None,
        track_number=song.track_number,
        year=song.year,
        composer=song.composer,
        duration_seconds=song.duration_seconds,
        format=song.format,
        bitrate=song.bitrate,
        media_type=str(getattr(song.media_type, "value", song.media_type)),
        file_path=song.file_path,
        physical_location=song.physical_location,
        notes=song.notes,
        favorite=bool(song.favorite),
        cover_path=song.album.cover_path if song.album else None,
        created_at=song.created_at,
    )


class SongRepository:
    """Consultas de músicas com filtros, ordenação e paginação."""

    def __init__(self, session: Session):
        self.session = session

    # ------------------------------------------------------------ internals

    @staticmethod
    def _text_clause(text: str):
        """Cláusula de busca textual em todos os campos relevantes.

        Usa a função SQL ``normlower`` (registrada na conexão): minúsculas
        e sem acentos — "agua" encontra "Águas", "aguas" encontra "Águas".
        """
        from ..database.connection import norm_lower

        needle = f"%{norm_lower(text.strip())}%"
        columns = [
            Song.title,
            Artist.name,
            Album.title,
            Genre.name,
            Song.composer,
            Song.format,
            Song.notes,
            Song.file_path,
            Song.physical_location,
            CD.identifier,
            HardDrive.name,
        ]
        clauses = [
            func.normlower(cast(column, String)).like(needle)
            for column in columns
        ]
        # ano e número da faixa também participam da busca textual
        clauses.append(func.normlower(cast(Song.year, String)).like(needle))
        clauses.append(func.normlower(cast(Song.track_number, String)).like(needle))
        return or_(*clauses)

    def _filtered(self, filters: SongFilters):
        # onclause explícito: há mais de um caminho FK songs↔albums↔cds
        stmt = (
            select(Song)
            .join(Artist, Song.artist_id == Artist.id)
            .outerjoin(Album, Song.album_id == Album.id)
            .outerjoin(Genre, Song.genre_id == Genre.id)
            .outerjoin(CD, Song.cd_id == CD.id)
            .outerjoin(HardDrive, Song.hard_drive_id == HardDrive.id)
        )
        conditions = []
        if filters.text and filters.text.strip():
            conditions.append(self._text_clause(filters.text))
        if filters.artist_id is not None:
            conditions.append(Song.artist_id == filters.artist_id)
        if filters.album_id is not None:
            conditions.append(Song.album_id == filters.album_id)
        if filters.genre_id is not None:
            conditions.append(Song.genre_id == filters.genre_id)
        if filters.cd_id is not None:
            conditions.append(Song.cd_id == filters.cd_id)
        if filters.hard_drive_id is not None:
            conditions.append(Song.hard_drive_id == filters.hard_drive_id)
        if filters.year is not None:
            conditions.append(Song.year == filters.year)
        if filters.media_type:
            conditions.append(Song.media_type == filters.media_type)
        if filters.format:
            conditions.append(Song.format == filters.format)
        if filters.favorite is not None:
            conditions.append(Song.favorite.is_(filters.favorite))
        if conditions:
            stmt = stmt.where(and_(*conditions))
        return stmt

    def _ordered(self, stmt, filters: SongFilters):
        order_column = _SORT_FIELDS.get(filters.sort_field, Song.title)
        direction = order_column.desc() if filters.sort_desc else order_column.asc()
        # chave secundária estável
        return stmt.order_by(direction, Song.id.asc())

    # ------------------------------------------------------------ consultas

    def count(self, filters: SongFilters | None = None) -> int:
        filters = filters or SongFilters()
        stmt = self._filtered(filters).with_only_columns(
            func.count(Song.id), maintain_column_froms=True
        )
        return int(self.session.execute(stmt).scalar() or 0)

    def page(self, filters: SongFilters | None = None) -> list[SongRow]:
        """Página de músicas com relacionamentos já carregados."""
        filters = filters or SongFilters()
        stmt = self._filtered(filters).options(
            joinedload(Song.artist),
            joinedload(Song.album),
            joinedload(Song.genre),
            joinedload(Song.cd),
            joinedload(Song.hard_drive),
        )
        stmt = self._ordered(stmt, filters)
        stmt = stmt.limit(max(1, filters.limit)).offset(max(0, filters.offset))
        return [_row_from_song(song) for song in self.session.scalars(stmt).unique()]

    def ids(self, filters: SongFilters | None = None) -> list[int]:
        """IDs que atendem aos filtros (ações em lote sem carregar tudo)."""
        filters = filters or SongFilters()
        stmt = self._filtered(filters).with_only_columns(Song.id)
        stmt = self._ordered(stmt, filters)
        return [int(row[0]) for row in self.session.execute(stmt)]

    def get(self, song_id: int) -> Song | None:
        stmt = (
            select(Song)
            .where(Song.id == song_id)
            .options(
                joinedload(Song.artist),
                joinedload(Song.album),
                joinedload(Song.genre),
                joinedload(Song.cd),
                joinedload(Song.hard_drive),
            )
        )
        return self.session.scalars(stmt).first()

    # ------------------------------------------------------------ mutações

    def add(self, song: Song) -> Song:
        self.session.add(song)
        self.session.flush()
        return song

    def delete(self, song_id: int) -> None:
        song = self.session.get(Song, song_id)
        if song is not None:
            self.session.delete(song)
            self.session.flush()

    def delete_many(self, song_ids: list[int]) -> int:
        deleted = 0
        for song_id in song_ids:
            song = self.session.get(Song, song_id)
            if song is not None:
                self.session.delete(song)
                deleted += 1
        self.session.flush()
        return deleted

    def set_favorite(self, song_ids: list[int], favorite: bool) -> int:
        from ..database.models import utcnow

        updated = 0
        for song_id in song_ids:
            song = self.session.get(Song, song_id)
            if song is not None:
                song.favorite = favorite
                song.favorited_at = utcnow() if favorite else None
                updated += 1
        self.session.flush()
        return updated

    # ------------------------------------------------------------ apoio

    def formats(self) -> list[str]:
        """Formatos distintos existentes na coleção (filtros)."""
        stmt = (
            select(Song.format)
            .where(Song.format.is_not(None))
            .distinct()
            .order_by(Song.format)
        )
        return [str(row[0]) for row in self.session.execute(stmt)]

    def years(self) -> list[int]:
        stmt = (
            select(Song.year)
            .where(Song.year.is_not(None))
            .distinct()
            .order_by(Song.year.desc())
        )
        return [int(row[0]) for row in self.session.execute(stmt)]
