"""Testes do MusicService: validação, CRUD, favoritos e auditoria."""

from __future__ import annotations

import pytest

from app.services.music_service import (
    MusicService,
    ValidationError,
)


def test_create_requires_title_and_artist(music):
    with pytest.raises(ValidationError, match="título"):
        music.create_song({"artist_name": "Alguém"})
    with pytest.raises(ValidationError, match="artista"):
        music.create_song({"title": "Sem artista"})


def test_create_rejects_unknown_fields(music):
    with pytest.raises(ValidationError, match="desconhecidos"):
        music.create_song({"title": "X", "artist_name": "Y",
                           "campo_invalido": 1})


def test_create_and_get_song(music, db):
    song_id = music.create_song({
        "title": "Wave", "artist_name": "Tom Jobim",
        "album_title": "Wave", "genre_name": "Bossa Nova",
        "year": 1967, "track_number": 1, "duration_seconds": 180,
        "format": "mp3",
    })
    song = music.get_song(song_id)
    assert song is not None
    assert song.title == "Wave"
    assert song.artist.name == "Tom Jobim"
    assert song.album.title == "Wave"
    assert song.genre.name == "Bossa Nova"
    assert song.year == 1967
    assert song.format == "MP3"  # normalizado para maiúsculas


def test_get_or_create_is_case_accent_insensitive(music, db):
    """“aguas” reutiliza “Águas” — unicidade sem acento/caixa."""
    first = music.create_song({"title": "T1", "artist_name": "Águas Limpas"})
    second = music.create_song({"title": "T2", "artist_name": "aguas limpas"})
    from app.database.connection import session_scope
    from app.database.models import Artist

    with session_scope() as session:
        assert session.query(Artist).count() == 1
    assert music.get_song(first).artist_id == music.get_song(second).artist_id


def test_update_song(music, db):
    song_id = music.create_song({"title": "Velho", "artist_name": "Alguém"})
    music.update_song(song_id, {
        "title": "Novo", "artist_name": "Alguém", "year": 2001,
    })
    song = music.get_song(song_id)
    assert song.title == "Novo"
    assert song.year == 2001


def test_update_missing_song(music, db):
    with pytest.raises(ValidationError, match="não encontrada"):
        music.update_song(999_999, {"title": "X", "artist_name": "Y"})


def test_favorite_toggle(music, db):
    a = music.create_song({"title": "A", "artist_name": "Z"})
    b = music.create_song({"title": "B", "artist_name": "Z"})
    assert music.set_favorite([a, b], True) == 2
    assert music.get_song(a).favorite is True
    assert music.set_favorite([a], False) == 1
    assert music.get_song(a).favorite is False


def test_delete_songs_keeps_files_and_artists(music, db):
    song_id = music.create_song({"title": "Apagar", "artist_name": "Segue"})
    assert music.delete_songs([song_id]) == 1
    assert music.get_song(song_id) is None
    from app.database.connection import session_scope
    from app.database.models import Artist

    with session_scope() as session:
        assert session.query(Artist).count() == 1  # artista permanece


def test_artist_crud_and_blocking_delete(music, db):
    artist_id = music.create_artist("Tom Jobim", country="Brasil")
    from app.database.connection import session_scope
    from app.database.models import Artist

    with session_scope() as session:
        artist = session.get(Artist, artist_id)
        assert artist.country == "Brasil"

    music.update_artist(artist_id, {"name": "Tom Jobim",
                                    "country": "Argentina"})
    with session_scope() as session:
        assert session.get(Artist, artist_id).country == "Argentina"

    # exclusão bloqueada enquanto houver músicas
    music.create_song({"title": "X", "artist_name": "Tom Jobim"})
    with pytest.raises(ValidationError):
        music.delete_artist(artist_id)


def test_genre_unique_normalized(music, db):
    genre_id = music.create_genre("Rock")
    with pytest.raises(ValidationError):
        music.create_genre("ROCK")
    music.update_genre(genre_id, "MPB")
    from app.database.connection import session_scope
    from app.database.models import Genre

    with session_scope() as session:
        assert session.query(Genre).count() == 1
        assert session.get(Genre, genre_id).name == "MPB"


def test_delete_genre_nulls_songs(music, db, seed_catalog):
    genre_id = seed_catalog["genre"]
    assert music.delete_genre(genre_id) >= 1
    from app.database.connection import session_scope
    from app.database.models import Song

    with session_scope() as session:
        songs = session.query(Song).all()
        assert songs and all(s.genre_id is None for s in songs)


def test_album_delete_keeps_songs(music, db, seed_catalog):
    album_id = seed_catalog["album"]
    music.delete_album(album_id)
    from app.database.connection import session_scope
    from app.database.models import Song

    with session_scope() as session:
        assert session.query(Song).count() == 2  # músicas permanecem


def test_audit_log_written(music, db):
    from app.database.connection import session_scope
    from app.database.models import AuditAction, AuditLog

    song_id = music.create_song({"title": "Auditada", "artist_name": "Z"})
    with session_scope() as session:
        logs = session.query(AuditLog).filter_by(
            entity_type="song", entity_id=song_id
        ).all()
        assert logs
        assert logs[0].action == AuditAction.INSERT
