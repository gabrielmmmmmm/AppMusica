"""Testes de pesquisa (buscas salvas/histórico) e relatórios."""

from __future__ import annotations


def test_search_normalizes_accents_and_case(db, music, seed_catalog):
    """“aguas” encontra “Águas de Março” (busca sem acento/caixa)."""
    from app.database.connection import session_scope
    from app.repositories.song_repository import SongFilters, SongRepository

    with session_scope() as session:
        rows = SongRepository(session).page(SongFilters(text="aguas"))
        assert [r.title for r in rows] == ["Águas de Março"]

        rows = SongRepository(session).page(SongFilters(text="CORCOVADO"))
        assert [r.title for r in rows] == ["Corcovado"]


def test_search_filters_by_year_and_genre(db, seed_catalog):
    from app.database.connection import session_scope
    from app.repositories.song_repository import SongFilters, SongRepository

    with session_scope() as session:
        repo = SongRepository(session)
        assert repo.count(SongFilters(year=1974)) == 2
        assert repo.count(SongFilters(year=1999)) == 0
        assert repo.count(SongFilters(genre_id=seed_catalog["genre"])) == 2


def test_saved_searches_roundtrip(db, music):
    from app.repositories.song_repository import SongFilters
    from app.services.search_service import SearchService

    service = SearchService()
    assert service.saved_searches() == []

    search_id = service.save_search(
        "Rock dos anos 70", SongFilters(text="rock", year=1975)
    )
    saved = service.saved_searches()
    assert len(saved) == 1
    name, filters = saved[0][1], saved[0][2]
    assert name == "Rock dos anos 70"
    assert filters["text"] == "rock"
    assert filters["year"] == 1975

    service.delete_search(search_id)
    assert service.saved_searches() == []


def test_history_dedupes_and_caps(db):
    from app.services.search_service import SearchService

    service = SearchService()
    for index in range(150):
        service.record(f"busca {index % 5}")  # repetidas
    history = service.history()
    assert sorted(history) == [
        "busca 0", "busca 1", "busca 2", "busca 3", "busca 4",
    ], "dedupe do histórico falhou"
    assert service.clear_history() > 0
    assert service.history() == []


def test_report_kpis_and_rows(db, seed_catalog, music):
    from app.services.report_service import REPORTS, ReportService

    service = ReportService()
    kpis = service.kpis()
    assert kpis["songs"] == 2
    assert kpis["artists"] == 1
    assert kpis["albums"] == 1
    assert kpis["genres"] == 1
    assert kpis["favorites"] == 0

    by_artist = service.rows("artist")
    assert by_artist == [("Elis Regina", 2)]

    by_year = service.rows("year")
    assert by_year == [("1974", 2)]

    # sem gênero é reportado à parte
    music.create_song({"title": "Órfã", "artist_name": "Elis Regina"})
    genres = dict(service.rows("genre"))
    assert genres["MPB"] == 2
    assert genres["Sem gênero"] == 1

    assert len(REPORTS) == 6
    assert service.rows("chave_inexistente") == []


def test_report_duration_format(db, music):
    from app.services.report_service import ReportService

    music.create_song({"title": "A", "artist_name": "Z",
                       "duration_seconds": 3600})
    music.create_song({"title": "B", "artist_name": "Z",
                       "duration_seconds": 120})
    assert ReportService().kpis()["duration_text"] == "1h 02min"
