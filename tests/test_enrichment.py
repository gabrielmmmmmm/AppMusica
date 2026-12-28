"""Testes do enriquecimento online (cache, clientes e serviço).

Sem rede real: ``httpx.MockTransport`` responde com payloads realistas.
"""

from __future__ import annotations

import json
import time

import httpx
import pytest

from app.services.enrichment import clients as clients_mod
from app.services.enrichment.cache import EnrichmentCache
from app.services.enrichment.clients import (
    CoverArtClient,
    EnrichmentError,
    MusicBrainzClient,
    WikipediaClient,
)

MB_ARTIST = {
    "artists": [{
        "id": "mbid-artist-1", "name": "Elis Regina", "country": "BR",
        "life-span": {"begin": "1945-03-29"},
    }]
}
MB_RELEASE_SEARCH = {
    "releases": [{"id": "mbid-album-1", "title": "Elis & Tom",
                  "date": "1974-01-01", "score": 100}]
}
MB_RELEASE = {
    "id": "mbid-album-1", "title": "Elis & Tom", "date": "1974-06-01",
    "label-info": [{"label": {"id": "l1", "name": "Philips"}}],
}
CAA_OK = {"images": [
    {"front": True, "image": "https://coverartarchive.org/x/Front.jpg"},
]}
WIKI_OK = {
    "extract": "Elis Regina foi uma cantora e compositora brasileira.",
    "content_urls": {"desktop": {
        "page": "https://pt.wikipedia.org/wiki/Elis_Regina"}},
}


@pytest.fixture()
def cache(tmp_path):
    return EnrichmentCache(directory=tmp_path / "cache", ttl_days=7)


@pytest.fixture(autouse=True)
def no_rate_limit(monkeypatch):
    monkeypatch.setattr(clients_mod, "MIN_INTERVAL_SECONDS", 0.0)


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _handler(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "musicbrainz.org":
        if path.endswith("/artist"):
            return httpx.Response(200, json=MB_ARTIST)
        if path.endswith("/release"):
            return httpx.Response(200, json=MB_RELEASE_SEARCH)
        if "/release/" in path:
            return httpx.Response(200, json=MB_RELEASE)
    if host == "coverartarchive.org":
        return httpx.Response(200, json=CAA_OK)
    if host.endswith("wikipedia.org"):
        return httpx.Response(200, json=WIKI_OK)
    return httpx.Response(500, json={"error": "inesperado"})


# ------------------------------------------------------------ cache

def test_cache_set_get_and_count(cache):
    assert cache.get("chave") is None
    cache.set("chave", {"valor": 42})
    assert cache.get("chave") == {"valor": 42}
    assert cache.count() == 1


def test_cache_expires(cache):
    path = cache._path("velha")
    path.write_text(json.dumps(
        {"stored_at": time.time() - 9 * 86400, "data": {"x": 1}}
    ), encoding="utf-8")
    assert cache.get("velha") is None


def test_cache_ignores_corrupted_file(cache):
    cache._path("ruim").write_text("{not json", encoding="utf-8")
    assert cache.get("ruim") is None


def test_cache_clear(cache):
    cache.set("a", {"x": 1})
    cache.set("b", {"x": 2})
    assert cache.clear() == 2
    assert cache.count() == 0


# ------------------------------------------------------------ clientes

def test_musicbrainz_search_and_cache(cache):
    http = _client(_handler)
    mb = MusicBrainzClient(cache=cache, client=http)
    hits = mb.search_artists("Elis Regina")
    assert [a["id"] for a in hits] == ["mbid-artist-1"]

    # segunda chamada vem do cache (nenhuma requisição nova)
    requests = {"count": 0}

    def counting(request):
        requests["count"] += 1
        return _handler(request)

    mb2 = MusicBrainzClient(cache=cache, client=_client(counting))
    mb2.search_artists("Elis Regina")
    assert requests["count"] == 0


def test_musicbrainz_release_details(cache):
    mb = MusicBrainzClient(cache=cache, client=_client(_handler))
    release = mb.release("mbid-album-1")
    assert release["date"] == "1974-06-01"
    assert release["label-info"][0]["label"]["name"] == "Philips"


def test_cover_art_front_and_404(cache):
    def handler(request):
        if request.url.path.endswith("sem-capa"):
            return httpx.Response(404, json={})
        return _handler(request)

    caa = CoverArtClient(cache=cache, client=_client(handler))
    assert caa.front_image_url("mbid-album-1") == \
        "https://coverartarchive.org/x/Front.jpg"
    assert caa.front_image_url("sem-capa") is None  # 404 vira None
    assert caa.front_image_url("sem-capa") is None  # cacheado


def test_wikipedia_summary(cache):
    wiki = WikipediaClient(cache=cache, client=_client(_handler))
    summary = wiki.summary("Elis Regina")
    assert summary and "cantora" in summary["extract"]
    assert summary["url"].endswith("Elis_Regina")


def test_network_error_becomes_enrichment_error(cache):
    def broken(request):
        raise httpx.ConnectError("sem rede", request=request)

    mb = MusicBrainzClient(cache=cache, client=_client(broken))
    with pytest.raises(EnrichmentError, match="MusicBrainz"):
        mb.search_artists("qualquer")


# ------------------------------------------------------------ serviço

@pytest.fixture()
def enrichment(db, cache):
    http = _client(_handler)
    from app.services.enrichment_service import EnrichmentService

    return EnrichmentService(
        cache=cache,
        musicbrainz=MusicBrainzClient(cache=cache, client=http),
        coverart=CoverArtClient(cache=cache, client=http),
        wikipedia=WikipediaClient(cache=cache, client=http),
    )


def test_propose_album_marks_empty_fields_only(enrichment, db, music):
    album_id = music.create_album({
        "artist_name": "Elis Regina", "title": "Elis & Tom",
        "release_year": 1974,
    })
    proposal = enrichment.propose_album(album_id)
    keys = {f.key: f for f in proposal.fields}

    # ano já preenchido com o mesmo valor → não é proposto
    assert "release_year" not in keys
    # gravadora vazia → proposta e marcada
    assert keys["label"].suggested == "Philips"
    assert keys["label"].selected is True
    assert "cover_path" in keys
    assert proposal.entity_title.startswith("Elis & Tom")


def test_apply_without_authorization_changes_nothing(enrichment, db, music):
    album_id = music.create_album({
        "artist_name": "Elis Regina", "title": "Elis & Tom",
        "release_year": 1974,
    })
    proposal = enrichment.propose_album(album_id)
    assert enrichment.apply(proposal, {}) == 0
    from app.database.connection import session_scope
    from app.database.models import Album

    with session_scope() as session:
        assert session.get(Album, album_id).label is None


def test_apply_with_authorization_grants_fields(enrichment, db, music):
    album_id = music.create_album({
        "artist_name": "Elis Regina", "title": "Elis & Tom",
        "release_year": 1974,
    })
    proposal = enrichment.propose_album(album_id)
    changed = enrichment.apply(proposal, proposal.selected_values())
    assert changed >= 2

    from app.database.connection import session_scope
    from app.database.models import Album

    with session_scope() as session:
        album = session.get(Album, album_id)
        assert album.label == "Philips"
        assert (album.external_ids or {}).get("musicbrainz") == "mbid-album-1"
        assert album.info_source and "MusicBrainz" in album.info_source


def test_artist_proposal_and_overwrite_protection(enrichment, db, music):
    artist_id = music.create_artist("Elis Regina")
    proposal = enrichment.propose_artist(artist_id)
    keys = {f.key: f for f in proposal.fields}
    assert keys["country"].suggested == "Brasil"
    assert keys["formation_year"].suggested == "1945"
    assert keys["biography"].selected is True

    enrichment.apply(proposal, proposal.selected_values())
    from app.database.connection import session_scope
    from app.database.models import Artist

    with session_scope() as session:
        artist = session.get(Artist, artist_id)
        assert artist.country == "Brasil"
        assert artist.biography and "cantora" in artist.biography

    # biografia já preenchida com o mesmo valor → nova proposta não a repete
    proposal2 = enrichment.propose_artist(artist_id)
    assert "biography" not in {f.key for f in proposal2.fields}


def test_disabled_sources_return_no_suggestions(enrichment, db, music):
    from app.services.settings_service import SettingsService

    settings = SettingsService()
    settings.set("musicbrainz_enabled", False)
    settings.set("wikipedia_enabled", False)

    artist_id = music.create_artist("Alguém")
    album_id = music.create_album({
        "artist_name": "Alguém", "title": "Disco",
    })
    # o serviço lê as configurações por instância própria
    enrichment.settings = settings
    assert enrichment.propose_artist(artist_id).fields == []
    assert enrichment.propose_album(album_id).fields == []


def test_missing_entity_returns_empty_proposal(enrichment, db):
    assert enrichment.propose_album(999_999).fields == []
    assert enrichment.propose_artist(999_999).fields == []
