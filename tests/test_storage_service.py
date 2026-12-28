"""Testes de armazenamento (CDs/HDs) e catálogo (álbuns/artistas)."""

from __future__ import annotations

import pytest

from app.services.music_service import ValidationError
from app.services.storage_service import StorageService


@pytest.fixture()
def storage(db):
    return StorageService()


def test_cd_crud_and_duplicate_block(storage, db):
    cd_id = storage.create_cd({"identifier": "CD-001", "name": "Coleção"})
    cards = storage.cd_cards()
    assert len(cards) == 1
    assert cards[0].identifier == "CD-001"

    with pytest.raises(ValidationError, match="existe um CD"):
        storage.create_cd({"identifier": "cd-001"})

    storage.update_cd(cd_id, {"identifier": "CD-001",
                              "name": "Outro nome"})
    assert storage.cd_cards()[0].name == "Outro nome"


def test_delete_cd_unlinks_songs(storage, db, seed_catalog, music):
    cd_id = storage.create_cd({"identifier": "CD-7"})
    song_id = music.create_song({
        "title": "No CD", "artist_name": "Elis Regina", "cd_id": cd_id,
    })
    assert storage.delete_cd(cd_id) >= 1
    assert music.get_song(song_id).cd_id is None  # desvinculada, não apagada
    assert music.get_song(song_id) is not None


def test_drive_crud_and_delete(storage, db, seed_catalog, music):
    drive_id = storage.create_drive({
        "identifier": "HD-001", "name": "HD Externo",
        "capacity_gb": 2000, "type": "HDD",
    })
    cards = storage.drive_cards()
    assert cards and cards[0].name == "HD Externo"

    with pytest.raises(ValidationError, match="existe um HD"):
        storage.create_drive({"identifier": "hd-001", "name": "Outro"})

    song_id = music.create_song({
        "title": "No HD", "artist_name": "Elis Regina",
        "hard_drive_id": drive_id,
    })
    storage.delete_drive(drive_id)
    assert music.get_song(song_id).hard_drive_id is None
    assert music.get_song(song_id) is not None


def test_favorites_on_cd_and_drive(storage, db):
    cd_id = storage.create_cd({"identifier": "CD-FAV"})
    storage.set_cd_favorite(cd_id, True)
    assert storage.cd_cards()[0].favorite is True

    drive_id = storage.create_drive({"identifier": "HD-FAV",
                                     "name": "HD Favorito"})
    storage.set_drive_favorite(drive_id, True)
    assert storage.drive_cards()[0].favorite is True


def test_album_create_requires_artist(db, music):
    with pytest.raises(ValidationError):
        music.create_album({"title": "Sem artista"})
    album_id = music.create_album({
        "artist_name": "Nova Artista", "title": "Primeiro",
        "release_year": 2020, "genre_name": "Pop",
    })
    from app.database.connection import session_scope
    from app.database.models import Album, Artist

    with session_scope() as session:
        album = session.get(Album, album_id)
        assert album.artist.name == "Nova Artista"
        assert album.genre.name == "Pop"
        # artista não duplicada em chamadas seguintes
        music.create_album({"artist_name": "nova artista", "title": "Segundo"})
        assert session.query(Artist).count() == 1
