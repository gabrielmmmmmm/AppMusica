"""Testes de importação/exportação (CSV e Excel)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest


@pytest.fixture()
def io_service(db):
    from app.services.import_export_service import ImportExportService

    return ImportExportService()


def _seed_two(music):
    music.create_song({"title": "Águas de Março", "artist_name": "Elis",
                       "year": 1974})
    music.create_song({"title": "Corcovado", "artist_name": "Elis",
                       "year": 1974})


def test_export_csv_and_excel_roundtrip(io_service, db, music, tmp_path):
    _seed_two(music)
    rows = io_service.collect()
    assert len(rows) == 2

    csv_path = tmp_path / "out.csv"
    assert io_service.export_csv(csv_path, rows) == 2
    with open(csv_path, encoding="utf-8-sig", newline="") as handle:
        table = list(csv.reader(handle, delimiter=";"))
    assert len(table) == 3
    titles = {line[0] for line in table[1:]}
    assert titles == {"Águas de Março", "Corcovado"}

    xlsx_path = tmp_path / "out.xlsx"
    assert io_service.export_excel(xlsx_path, rows) == 2
    from openpyxl import load_workbook

    sheet = load_workbook(xlsx_path).active
    values = list(sheet.iter_rows(values_only=True))
    assert len(values) == 3
    assert values[0][0] == "Título"
    assert {row[0] for row in values[1:]} == titles


def test_collect_respects_filters(io_service, db, music):
    _seed_two(music)
    from app.repositories.song_repository import SongFilters

    filtered = io_service.collect(SongFilters(text="corcovado"))
    assert [row["title"] for row in filtered] == ["Corcovado"]


def test_parse_and_validate_csv(io_service, db, tmp_path):
    path = tmp_path / "in.csv"
    path.write_text(
        "Título;Artista;Ano;Formato\n"
        "Wave;Tom Jobim;1967;mp3\n"
        ";Sem título;;\n"
        "Sem artista;;;\n"
        "Ano ruim;Alguém;abc;\n",
        encoding="utf-8",
    )
    rows = io_service.parse_file(path)
    assert len(rows) == 4

    preview = io_service.validate_rows(rows)
    assert len(preview.valid) == 1
    assert len(preview.invalid) == 3
    assert "Título vazio" in preview.invalid[0].error
    assert "Artista vazio" in preview.invalid[1].error
    assert "Ano inválido" in preview.invalid[2].error
    assert preview.valid[0].data["year"] == 1967  # string → int


def test_import_only_valid_rows(io_service, db, music, tmp_path):
    path = tmp_path / "in.csv"
    path.write_text(
        "Título;Artista\n"
        "Válida;Alguém\n"
        ";Só tem artista\n",
        encoding="utf-8",
    )
    preview = io_service.validate_rows(io_service.parse_file(path))
    assert len(preview.valid) == 1
    assert len(preview.invalid) == 1
    result = io_service.import_rows(preview.rows)
    assert result["imported"] == 1
    assert len(result["failed"]) == 1

    from app.database.connection import session_scope
    from app.database.models import Song

    with session_scope() as session:
        assert session.query(Song).count() == 1


def test_import_excel(io_service, db, music, tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "in.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Title", "Artist", "Year"])
    sheet.append(["Black Orpheus", "Stan Getz", "1962"])
    workbook.save(path)

    preview = io_service.validate_rows(io_service.parse_file(path))
    assert len(preview.valid) == 1
    result = io_service.import_rows(preview.rows)
    assert result["imported"] == 1

    from app.database.connection import session_scope
    from app.database.models import Song

    with session_scope() as session:
        song = session.query(Song).one()
        assert song.title == "Black Orpheus"
        assert song.year == 1962


def test_import_reads_latin1(io_service, db, tmp_path):
    path = tmp_path / "latin.csv"
    path.write_bytes("Título;Artista\nAçaí;João\n".encode("cp1252"))
    rows = io_service.parse_file(path)
    assert rows[0].data["title"] == "Açaí"


def test_import_links_existing_cd_only(io_service, db, music, tmp_path):
    """CD inexistente não é criado (só vinculado se já existir)."""
    from app.services.storage_service import StorageService

    StorageService().create_cd({"identifier": "CD-9"})
    path = tmp_path / "cd.csv"
    path.write_text(
        "Título;Artista;CD\nCom CD;Alguém;CD-9\nSem CD;Outro;CD-404\n",
        encoding="utf-8",
    )
    preview = io_service.validate_rows(io_service.parse_file(path))
    io_service.import_rows(preview.rows)

    from app.database.connection import session_scope
    from app.database.models import CD, Song

    with session_scope() as session:
        assert session.query(CD).count() == 1  # CD-404 não foi criado
        linked = session.query(Song).filter_by(title="Com CD").one()
        unlinked = session.query(Song).filter_by(title="Sem CD").one()
        assert linked.cd_id is not None
        assert unlinked.cd_id is None
