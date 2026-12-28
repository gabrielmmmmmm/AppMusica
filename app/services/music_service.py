"""Serviço de cadastro/edição de músicas (regras de negócio + auditoria.

Responsabilidades:
- validar dados obrigatórios (título e artista) antes de gravar;
- resolver/criar artistas, álbuns e gêneros por nome (autocompletar);
- gravar músicas novas e editar existentes SEM sobrescrever dados
  preenchidos sem autorização (o diálogo só pede o que falta);
- registrar cada operação na auditoria (``audit_logs``);
- excluir e favoritar em lote.
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database.connection import norm_lower, session_scope
from ..database.models import (
    Album,
    Artist,
    AuditAction,
    CD,
    Genre,
    Song,
    SongMediaType,
    utcnow,
)
from .audit_service import log_action

logger = logging.getLogger(__name__)

# campos aceitos no dicionário de dados da música
_SONG_FIELDS = {
    "title", "artist_name", "album_title", "genre_name", "year",
    "track_number", "composer", "duration_seconds", "format", "bitrate",
    "media_type", "file_path", "physical_location", "notes",
    "cd_id", "hard_drive_id",
}


class ValidationError(ValueError):
    """Erro de validação com mensagem amigável para o usuário."""


class MusicService:
    """CRUD de músicas com validação e auditoria."""

    # ------------------------------------------------------------ leitura

    def get_song(self, song_id: int) -> Song | None:
        """Carrega a música com relacionamentos (seguro fora da sessão)."""
        from sqlalchemy.orm import joinedload

        with session_scope() as session:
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
            return session.scalars(stmt).first()

    # ------------------------------------------------------------ escrita

    def create_song(self, data: dict) -> int:
        """Cria uma música; retorna o id. Levanta ``ValidationError``."""
        clean = self._validate(data)
        with session_scope() as session:
            song = self._build_song(session, clean)
            session.add(song)
            session.flush()
            song_id = song.id
        log_action(
            AuditAction.INSERT, "song", song_id,
            details={"title": clean["title"], "artist": clean["artist_name"]},
        )
        return song_id

    def update_song(self, song_id: int, data: dict) -> None:
        """Atualiza uma música existente; levanta ``ValidationError``."""
        clean = self._validate(data)
        with session_scope() as session:
            song = session.get(Song, song_id)
            if song is None:
                raise ValidationError("Música não encontrada.")
            changed = self._apply(session, song, clean)
        log_action(
            AuditAction.UPDATE, "song", song_id,
            details={"title": clean["title"], "fields": sorted(changed)},
        )

    def delete_songs(self, song_ids: list[int]) -> int:
        """Exclui registros de músicas (os arquivos de áudio NÃO são apagados)."""
        deleted = 0
        removed: list[tuple[int, str]] = []
        with session_scope() as session:
            for song_id in song_ids:
                song = session.get(Song, song_id)
                if song is None:
                    continue
                removed.append((song_id, song.title))
                session.delete(song)
                deleted += 1
        # auditoria após fechar a transação (evita conexão concorrente)
        for song_id, title in removed:
            log_action(
                AuditAction.DELETE, "song", song_id, details={"title": title}
            )
        return deleted

    def set_favorite(self, song_ids: list[int], favorite: bool) -> int:
        """Marca/desmarca músicas como favoritas."""
        updated = 0
        with session_scope() as session:
            for song_id in song_ids:
                song = session.get(Song, song_id)
                if song is None:
                    continue
                song.favorite = favorite
                song.favorited_at = utcnow() if favorite else None
                updated += 1
        return updated

    # ------------------------------------------------------------ validação

    @staticmethod
    def _validate(data: dict) -> dict:
        unknown = set(data) - _SONG_FIELDS
        if unknown:
            raise ValidationError(f"Campos desconhecidos: {', '.join(sorted(unknown))}")

        clean = dict(data)
        title = str(clean.get("title") or "").strip()
        if not title:
            raise ValidationError("O título da música é obrigatório.")
        clean["title"] = title

        artist_name = str(clean.get("artist_name") or "").strip()
        if not artist_name:
            raise ValidationError("O artista é obrigatório.")
        clean["artist_name"] = artist_name

        clean["album_title"] = str(clean.get("album_title") or "").strip() or None
        clean["genre_name"] = str(clean.get("genre_name") or "").strip() or None
        clean["composer"] = str(clean.get("composer") or "").strip() or None
        clean["file_path"] = str(clean.get("file_path") or "").strip() or None
        clean["physical_location"] = (
            str(clean.get("physical_location") or "").strip() or None
        )
        clean["notes"] = str(clean.get("notes") or "").strip() or None
        clean["format"] = str(clean.get("format") or "").strip().upper() or None

        for key in ("year", "track_number", "duration_seconds", "bitrate"):
            value = clean.get(key)
            clean[key] = int(value) if value is not None else None

        media_type = clean.get("media_type") or SongMediaType.DIGITAL.value
        if media_type not in (SongMediaType.DIGITAL.value, SongMediaType.PHYSICAL.value):
            raise ValidationError("Tipo de mídia inválido.")
        clean["media_type"] = media_type
        return clean

    # ------------------------------------------------------------ persistência

    @staticmethod
    def _build_song(session: Session, data: dict) -> Song:
        artist = MusicService.get_or_create_artist(session, data["artist_name"])
        album = None
        if data.get("album_title"):
            album = MusicService.get_or_create_album(
                session, artist.id, data["album_title"]
            )
        genre = None
        if data.get("genre_name"):
            genre = MusicService.get_or_create_genre(session, data["genre_name"])

        return Song(
            title=data["title"],
            artist_id=artist.id,
            album_id=album.id if album else None,
            genre_id=genre.id if genre else None,
            year=data.get("year"),
            track_number=data.get("track_number"),
            composer=data.get("composer"),
            duration_seconds=data.get("duration_seconds"),
            format=data.get("format"),
            bitrate=data.get("bitrate"),
            media_type=data.get("media_type"),
            file_path=data.get("file_path"),
            physical_location=data.get("physical_location"),
            notes=data.get("notes"),
            cd_id=data.get("cd_id"),
            hard_drive_id=data.get("hard_drive_id"),
        )

    @classmethod
    def _apply(cls, session: Session, song: Song, data: dict) -> set[str]:
        changed: set[str] = set()

        def set_field(attr: str, value) -> None:  # noqa: ANN001
            if getattr(song, attr) != value:
                setattr(song, attr, value)
                changed.add(attr)

        artist = cls.get_or_create_artist(session, data["artist_name"])
        set_field("artist_id", artist.id)

        if data.get("album_title"):
            album = cls.get_or_create_album(session, artist.id, data["album_title"])
            set_field("album_id", album.id)
        else:
            set_field("album_id", None)

        if data.get("genre_name"):
            genre = cls.get_or_create_genre(session, data["genre_name"])
            set_field("genre_id", genre.id)
        else:
            set_field("genre_id", None)

        for attr in (
            "title", "year", "track_number", "composer", "duration_seconds",
            "format", "bitrate", "media_type", "file_path",
            "physical_location", "notes", "cd_id", "hard_drive_id",
        ):
            set_field(attr, data.get(attr))
        return changed

    # ------------------------------------------------------------ artistas

    def create_artist(self, name: str, **fields) -> int:
        """Cria um artista novo; retorna o id."""
        name = str(name or "").strip()
        if not name:
            raise ValidationError("O nome do artista é obrigatório.")
        with session_scope() as session:
            existing = session.scalars(
                select(Artist).where(
                    func.normlower(Artist.name) == norm_lower(name)
                )
            ).first()
            if existing is not None:
                raise ValidationError("Já existe um artista com esse nome.")
            artist = Artist(name=name)
            self._apply_artist_fields(artist, fields)
            session.add(artist)
            session.flush()
            artist_id = artist.id
        log_action(AuditAction.INSERT, "artist", artist_id, details={"name": name})
        return artist_id

    def update_artist(self, artist_id: int, data: dict) -> None:
        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            if artist is None:
                raise ValidationError("Artista não encontrado.")
            name = str(data.get("name") or "").strip()
            if not name:
                raise ValidationError("O nome do artista é obrigatório.")
            # nome único (ignorando acento/caixa)
            other = session.scalars(
                select(Artist).where(
                    func.normlower(Artist.name) == norm_lower(name),
                    Artist.id != artist_id,
                )
            ).first()
            if other is not None:
                raise ValidationError("Já existe um artista com esse nome.")
            artist.name = name
            self._apply_artist_fields(artist, data)
        log_action(AuditAction.UPDATE, "artist", artist_id, details={"name": name})

    def delete_artist(self, artist_id: int) -> None:
        """Exclusão bloqueada pelo banco quando há vínculos (RESTRICT)."""
        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            if artist is None:
                return
            songs = session.scalar(
                select(func.count(Song.id)).where(Song.artist_id == artist_id)
            ) or 0
            albums = session.scalar(
                select(func.count(Album.id)).where(Album.artist_id == artist_id)
            ) or 0
            cds = session.scalar(
                select(func.count(CD.id)).where(CD.artist_id == artist_id)
            ) or 0
            if songs or albums or cds:
                parts = []
                if songs:
                    parts.append(f"{songs} música(s)")
                if albums:
                    parts.append(f"{albums} álbum(ns)")
                if cds:
                    parts.append(f"{cds} CD(s)")
                raise ValidationError(
                    "Não é possível excluir: o artista tem "
                    + ", ".join(parts)
                    + " vinculados. Exclua-os primeiro."
                )
            name = artist.name
            session.delete(artist)
        log_action(
            AuditAction.DELETE, "artist", artist_id, details={"name": name}
        )

    @staticmethod
    def _apply_artist_fields(artist: Artist, fields: dict) -> None:
        if "country" in fields:
            artist.country = str(fields["country"] or "").strip() or None
        if "formation_year" in fields:
            artist.formation_year = fields["formation_year"] or None
        if "biography" in fields:
            artist.biography = str(fields["biography"] or "").strip() or None
        if "notes" in fields:
            artist.notes = str(fields["notes"] or "").strip() or None

    def set_artist_favorite(self, artist_id: int, favorite: bool) -> None:
        from ..database.models import utcnow

        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            if artist is not None:
                artist.favorite = favorite
                artist.favorited_at = utcnow() if favorite else None

    # ------------------------------------------------------------ álbuns

    def create_album(self, data: dict) -> int:
        """Cria um álbum (artista/gênero são criados se não existirem)."""
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValidationError("O título do álbum é obrigatório.")
        artist_name = str(data.get("artist_name") or "").strip()
        if not artist_name:
            raise ValidationError("O artista é obrigatório.")
        year = data.get("release_year") or None

        with session_scope() as session:
            artist = MusicService.get_or_create_artist(session, artist_name)
            # identidade do álbum: artista + título + ano (constraint do BD)
            existing = session.scalars(
                select(Album).where(
                    Album.artist_id == artist.id,
                    func.normlower(Album.title) == norm_lower(title),
                    Album.release_year == year if year is not None
                    else Album.release_year.is_(None),
                )
            ).first()
            if existing is not None:
                raise ValidationError(
                    "Este álbum já existe para o artista (mesmo título/ano)."
                )
            genre = None
            genre_name = str(data.get("genre_name") or "").strip()
            if genre_name:
                genre = MusicService.get_or_create_genre(session, genre_name)
            album = Album(
                artist_id=artist.id,
                title=title,
                release_year=year,
                label=str(data.get("label") or "").strip() or None,
                description=str(data.get("description") or "").strip() or None,
                notes=str(data.get("notes") or "").strip() or None,
                genre_id=genre.id if genre else None,
                cd_id=data.get("cd_id") or None,
            )
            session.add(album)
            session.flush()
            album_id = album.id
        log_action(
            AuditAction.INSERT, "album", album_id,
            details={"title": title, "artist": artist_name},
        )
        return album_id

    def update_album(self, album_id: int, data: dict) -> None:
        with session_scope() as session:
            album = session.get(Album, album_id)
            if album is None:
                raise ValidationError("Álbum não encontrado.")
            title = str(data.get("title") or "").strip()
            if not title:
                raise ValidationError("O título do álbum é obrigatório.")
            album.title = title
            if "artist_name" in data:
                artist_name = str(data.get("artist_name") or "").strip()
                if not artist_name:
                    raise ValidationError("O artista é obrigatório.")
                album.artist_id = MusicService.get_or_create_artist(
                    session, artist_name
                ).id
            if "release_year" in data:
                album.release_year = data["release_year"] or None
            if "label" in data:
                album.label = str(data["label"] or "").strip() or None
            if "description" in data:
                album.description = str(data["description"] or "").strip() or None
            if "notes" in data:
                album.notes = str(data["notes"] or "").strip() or None
            if "cd_id" in data:
                album.cd_id = data["cd_id"] or None
            if "genre_name" in data:
                genre_name = str(data["genre_name"] or "").strip()
                album.genre_id = (
                    MusicService.get_or_create_genre(session, genre_name).id
                    if genre_name else None
                )
        log_action(AuditAction.UPDATE, "album", album_id, details={"title": title})

    def delete_album(self, album_id: int) -> int:
        """Exclui o álbum; as músicas NÃO são excluídas (vínculo desligado)."""
        with session_scope() as session:
            album = session.get(Album, album_id)
            if album is None:
                return 0
            title = album.title
            linked = session.scalar(
                select(func.count(Song.id)).where(Song.album_id == album_id)
            ) or 0
            session.delete(album)
        log_action(
            AuditAction.DELETE, "album", album_id,
            details={"title": title, "songs_unlinked": linked},
        )
        return linked

    def set_album_favorite(self, album_id: int, favorite: bool) -> None:
        from ..database.models import utcnow

        with session_scope() as session:
            album = session.get(Album, album_id)
            if album is not None:
                album.favorite = favorite
                album.favorited_at = utcnow() if favorite else None

    # ------------------------------------------------------------ gêneros

    def create_genre(self, name: str) -> int:
        """Cria um gênero novo; retorna o id (único sem acento/caixa)."""
        name = str(name or "").strip()
        if not name:
            raise ValidationError("O nome do gênero é obrigatório.")
        with session_scope() as session:
            existing = session.scalars(
                select(Genre).where(
                    func.normlower(Genre.name) == norm_lower(name)
                )
            ).first()
            if existing is not None:
                raise ValidationError("Já existe um gênero com esse nome.")
            genre = Genre(name=name)
            session.add(genre)
            session.flush()
            genre_id = genre.id
        log_action(AuditAction.INSERT, "genre", genre_id, details={"name": name})
        return genre_id

    def update_genre(self, genre_id: int, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            raise ValidationError("O nome do gênero é obrigatório.")
        with session_scope() as session:
            genre = session.get(Genre, genre_id)
            if genre is None:
                raise ValidationError("Gênero não encontrado.")
            other = session.scalars(
                select(Genre).where(
                    func.normlower(Genre.name) == norm_lower(name),
                    Genre.id != genre_id,
                )
            ).first()
            if other is not None:
                raise ValidationError("Já existe um gênero com esse nome.")
            genre.name = name
        log_action(AuditAction.UPDATE, "genre", genre_id, details={"name": name})

    def delete_genre(self, genre_id: int) -> int:
        """Exclui o gênero; as músicas apenas perdem o vínculo (SET NULL)."""
        with session_scope() as session:
            genre = session.get(Genre, genre_id)
            if genre is None:
                return 0
            name = genre.name
            linked = session.scalar(
                select(func.count(Song.id)).where(Song.genre_id == genre_id)
            ) or 0
            session.delete(genre)
        log_action(
            AuditAction.DELETE, "genre", genre_id,
            details={"name": name, "songs_unlinked": linked},
        )
        return linked

    # ------------------------------------------------------------ lookup/criação

    @staticmethod
    def get_or_create_artist(session: Session, name: str) -> Artist:
        stmt = select(Artist).where(func.normlower(Artist.name) == norm_lower(name))
        artist = session.scalars(stmt).first()
        if artist is None:
            artist = Artist(name=name)
            session.add(artist)
            session.flush()
        return artist

    @staticmethod
    def get_or_create_genre(session: Session, name: str) -> Genre:
        stmt = select(Genre).where(func.normlower(Genre.name) == norm_lower(name))
        genre = session.scalars(stmt).first()
        if genre is None:
            genre = Genre(name=name)
            session.add(genre)
            session.flush()
        return genre

    @staticmethod
    def get_or_create_album(session: Session, artist_id: int, title: str) -> Album:
        stmt = select(Album).where(
            Album.artist_id == artist_id,
            func.normlower(Album.title) == norm_lower(title),
        )
        album = session.scalars(stmt).first()
        if album is None:
            album = Album(artist_id=artist_id, title=title)
            session.add(album)
            session.flush()
        return album
