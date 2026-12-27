"""Modelos SQLAlchemy do banco de dados da coleção musical.

Estrutura relacional (sem "tabela gigante"):

    artists 1───N albums 1───N songs
    genres  1───N songs
    cds     1───N songs        (albums.cd_id liga álbum ↔ CD)
    hard_drives 1───N storage_locations 1───N song_storage_locations N───1 songs

Decisões de projeto:
- ``favorite`` é coluna nas tabelas songs/artists/albums (consultas simples,
  integridade referencial real); a data de favoritação fica em ``favorited_at``.
- Chaves estrangeiras com comportamento seguro: exclusão de artista com
  músicas/álbuns é bloqueada (RESTRICT); demais vínculos são desligados
  (SET NULL) ou mantidos (RESTRICT) conforme a natureza do dado.
- Campos externos (MusicBrainz etc.) em ``external_ids`` (JSON) +
  ``info_source``/``info_source_url``/``info_updated_at``.
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """Data/hora atual em UTC (timezone-aware)."""
    return datetime.now(timezone.utc)


def _enum(enum_cls: type[enum.Enum], length: int = 20) -> Enum:
    """Coluna Enum persistindo o *valor* (não o nome) como VARCHAR + CHECK."""
    return Enum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


# ---------------------------------------------------------------- enums


class SongMediaType(str, enum.Enum):
    PHYSICAL = "PHYSICAL"      # música de CD
    DIGITAL = "DIGITAL"        # música em arquivo (HD)


class AlbumMediaType(str, enum.Enum):
    CD = "CD"
    DIGITAL = "DIGITAL"


class CdCondition(str, enum.Enum):
    NEW = "NEW"            # novo
    GOOD = "GOOD"          # bom
    FAIR = "FAIR"          # regular
    POOR = "POOR"          # ruim
    DAMAGED = "DAMAGED"    # danificado


class DriveType(str, enum.Enum):
    HDD = "HDD"
    SSD = "SSD"
    EXTERNAL = "EXTERNAL"


class AuditAction(str, enum.Enum):
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    IMPORT = "IMPORT"
    EXPORT = "EXPORT"
    BACKUP = "BACKUP"
    RESTORE = "RESTORE"
    ENRICH = "ENRICH"


# ---------------------------------------------------------------- base


class Base(DeclarativeBase):
    """Base comum a todos os modelos."""


# ---------------------------------------------------------------- artistas


class Artist(Base):
    __tablename__ = "artists"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    photo_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    biography: Mapped[str | None] = mapped_column(Text, nullable=True)
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    formation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    favorited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    external_ids: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    info_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    info_source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    info_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    # Exclusão de artista com vínculos é bloqueada pelo banco (RESTRICT)
    # quando há álbuns/músicas — requisito: "excluir apenas quando não
    # houver vínculos".
    albums: Mapped[list["Album"]] = relationship(back_populates="artist")
    songs: Mapped[list["Song"]] = relationship(back_populates="artist")
    cds: Mapped[list["CD"]] = relationship(back_populates="artist")


# ---------------------------------------------------------------- gêneros


class Genre(Base):
    __tablename__ = "genres"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)

    songs: Mapped[list["Song"]] = relationship(back_populates="genre")


# ---------------------------------------------------------------- CDs


class CD(Base):
    __tablename__ = "cds"

    id: Mapped[int] = mapped_column(primary_key=True)
    identifier: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    artist_id: Mapped[int | None] = mapped_column(
        ForeignKey("artists.id", ondelete="SET NULL"), nullable=True, index=True
    )
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    track_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)  # localização física
    shelf: Mapped[str | None] = mapped_column(String(60), nullable=True)      # estante
    drawer: Mapped[str | None] = mapped_column(String(60), nullable=True)     # caixa/gaveta
    box: Mapped[str | None] = mapped_column(String(60), nullable=True)
    condition: Mapped[str | None] = mapped_column(
        _enum(CdCondition, 20), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    favorited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    artist: Mapped[Artist | None] = relationship(back_populates="cds")
    albums: Mapped[list["Album"]] = relationship(back_populates="cd")
    songs: Mapped[list["Song"]] = relationship(back_populates="cd")


# ---------------------------------------------------------------- álbuns


class Album(Base):
    __tablename__ = "albums"
    __table_args__ = (
        UniqueConstraint("artist_id", "title", "release_year", name="uq_album_identity"),
        Index("ix_albums_title", "title"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    artist_id: Mapped[int] = mapped_column(
        ForeignKey("artists.id", ondelete="RESTRICT"), index=True
    )
    genre_id: Mapped[int | None] = mapped_column(
        ForeignKey("genres.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cd_id: Mapped[int | None] = mapped_column(
        ForeignKey("cds.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500))
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)   # gravadora
    track_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    media_type: Mapped[str | None] = mapped_column(_enum(AlbumMediaType, 16), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    favorited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    external_ids: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    info_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    info_source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    info_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    artist: Mapped[Artist] = relationship(back_populates="albums")
    genre: Mapped[Genre | None] = relationship()
    cd: Mapped[CD | None] = relationship(back_populates="albums")
    # Excluir um álbum NÃO exclui as músicas: os vínculos são desligados
    # (ON DELETE SET NULL) — nunca executamos ações destrutivas implícitas.
    songs: Mapped[list["Song"]] = relationship(
        back_populates="album", passive_deletes=True
    )


# ---------------------------------------------------------------- HDs


class HardDrive(Base):
    __tablename__ = "hard_drives"

    id: Mapped[int] = mapped_column(primary_key=True)
    identifier: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    capacity_gb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type: Mapped[str | None] = mapped_column(_enum(DriveType, 16), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    favorited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    storage_locations: Mapped[list["StorageLocation"]] = relationship(
        back_populates="hard_drive", cascade="all, delete-orphan", passive_deletes=True
    )
    songs: Mapped[list["Song"]] = relationship(back_populates="hard_drive")


# ---------------------------------------------------------------- localizações


class StorageLocation(Base):
    """Ponto de raiz de arquivos dentro de um HD (ex.: /Musicas/MP3)."""

    __tablename__ = "storage_locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    hard_drive_id: Mapped[int] = mapped_column(
        ForeignKey("hard_drives.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(255))
    path_root: Mapped[str] = mapped_column(String(1024))

    hard_drive: Mapped[HardDrive] = relationship(back_populates="storage_locations")
    song_links: Mapped[list["SongStorageLocation"]] = relationship(
        back_populates="location", cascade="all, delete-orphan", passive_deletes=True
    )


class SongStorageLocation(Base):
    """Múltiplas localizações (caminhos) para a mesma música (requisito 11)."""

    __tablename__ = "song_storage_locations"
    __table_args__ = (
        UniqueConstraint("song_id", "location_id", "relative_path", name="uq_song_path"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(
        ForeignKey("songs.id", ondelete="CASCADE"), index=True
    )
    location_id: Mapped[int] = mapped_column(
        ForeignKey("storage_locations.id", ondelete="CASCADE"), index=True
    )
    relative_path: Mapped[str] = mapped_column(String(1024))
    exists_flag: Mapped[bool] = mapped_column(Boolean, default=True)

    song: Mapped["Song"] = relationship(back_populates="storage_locations")
    location: Mapped[StorageLocation] = relationship(back_populates="song_links")


# ---------------------------------------------------------------- músicas


class Song(Base):
    __tablename__ = "songs"
    __table_args__ = (
        Index("ix_songs_title", "title"),
        Index("ix_songs_artist_id", "artist_id"),
        Index("ix_songs_album_id", "album_id"),
        Index("ix_songs_genre_id", "genre_id"),
        Index("ix_songs_year", "year"),
        Index("ix_songs_track", "track_number"),
        Index("ix_songs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    # índices de title/artist/album/genre/year/track/created_at são
    # declarados explicitamente em __table_args__ (nomes personalizados)
    artist_id: Mapped[int] = mapped_column(
        ForeignKey("artists.id", ondelete="RESTRICT")
    )
    album_id: Mapped[int | None] = mapped_column(
        ForeignKey("albums.id", ondelete="SET NULL"), nullable=True
    )
    genre_id: Mapped[int | None] = mapped_column(
        ForeignKey("genres.id", ondelete="SET NULL"), nullable=True
    )
    cd_id: Mapped[int | None] = mapped_column(
        ForeignKey("cds.id", ondelete="SET NULL"), nullable=True, index=True
    )
    hard_drive_id: Mapped[int | None] = mapped_column(
        ForeignKey("hard_drives.id", ondelete="SET NULL"), nullable=True, index=True
    )
    track_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    composer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    format: Mapped[str | None] = mapped_column(String(20), nullable=True)   # MP3, FLAC…
    bitrate: Mapped[int | None] = mapped_column(Integer, nullable=True)    # kbps
    media_type: Mapped[str] = mapped_column(
        _enum(SongMediaType, 16), default=SongMediaType.DIGITAL.value
    )
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    physical_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    favorited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    external_ids: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    info_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    info_source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    info_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )

    artist: Mapped[Artist] = relationship(back_populates="songs")
    album: Mapped[Album | None] = relationship(back_populates="songs")
    genre: Mapped[Genre | None] = relationship(back_populates="songs")
    cd: Mapped[CD | None] = relationship(back_populates="songs")
    hard_drive: Mapped[HardDrive | None] = relationship(back_populates="songs")
    storage_locations: Mapped[list[SongStorageLocation]] = relationship(
        back_populates="song", cascade="all, delete-orphan", passive_deletes=True
    )


# ---------------------------------------------------------------- favoritos


# A favoritação é uma coluna nas entidades (favorite/favorited_at) para
# manter integridade referencial real e consultas rápidas.
# A tabela "favorites" do plano foi substituída por essa coluna — decisão
# registrada na Etapa 2 (ver README, seção "Decisões de projeto").


# ---------------------------------------------------------------- pesquisas


class SavedSearch(Base):
    __tablename__ = "saved_searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    query: Mapped[dict] = mapped_column(JSON)   # filtros combinados
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchHistory(Base):
    __tablename__ = "search_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    query_text: Mapped[str] = mapped_column(String(500), index=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- configurações


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[dict | str | int | bool | None] = mapped_column(JSON, nullable=True)


# ---------------------------------------------------------------- auditoria


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(_enum(AuditAction, 16))
    entity_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
