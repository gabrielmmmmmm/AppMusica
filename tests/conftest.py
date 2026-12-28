"""Fixtures compartilhadas da suíte pytest.

Cada teste roda contra um banco SQLite em diretório temporário (sem
tocar na coleção real do usuário) e o engine é descartado ao final.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Banco novo e isolado para cada teste."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from app.database.connection import init_db, reset_engine

    reset_engine()
    init_db()
    yield
    reset_engine()


@pytest.fixture()
def music(db):
    """Serviço de músicas sobre o banco isolado."""
    from app.services.music_service import MusicService

    return MusicService()


@pytest.fixture()
def seed_catalog(db):
    """Artista + álbum + gênero + 2 músicas; devolve os ids."""
    from app.database.connection import session_scope
    from app.database.models import Album, Artist, Genre, Song

    with session_scope() as session:
        artist = Artist(name="Elis Regina")
        session.add(artist)
        session.flush()
        genre = Genre(name="MPB")
        session.add(genre)
        session.flush()
        album = Album(
            artist_id=artist.id, title="Elis & Tom", release_year=1974
        )
        session.add(album)
        session.flush()
        session.add_all([
            Song(title="Águas de Março", artist_id=artist.id,
                 album_id=album.id, genre_id=genre.id, year=1974),
            Song(title="Corcovado", artist_id=artist.id,
                 album_id=album.id, genre_id=genre.id, year=1974),
        ])
        session.flush()
        return {
            "artist": artist.id,
            "album": album.id,
            "genre": genre.id,
        }
