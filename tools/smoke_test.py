"""Teste de fumaça da interface (roda offscreen, sem interação).

Uso: ``python tools/smoke_test.py``
Cria dados de exemplo em um banco temporário, abre a janela, verifica o
dashboard e salva uma captura de tela em ``tools/smoke_preview.png``.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# diretório de dados temporário (não toca no banco real)
_TMP = Path(tempfile.mkdtemp(prefix="mcm_smoke_"))
os.environ["LOCALAPPDATA"] = str(_TMP)
os.environ["XDG_DATA_HOME"] = str(_TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# o platform "offscreen" do Qt não carrega fontes sozinho no Windows
if sys.platform.startswith("win"):
    _fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if _fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(_fonts))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import config  # noqa: E402
from app.core.logging_setup import setup_logging  # noqa: E402
from app.core.paths import ensure_all_dirs  # noqa: E402


def _seed_data() -> None:
    """Insere dados mínimos para exercitar o dashboard."""
    from app.database.connection import session_scope
    from app.database.models import Album, Artist, CD, Genre, Song, SongMediaType

    with session_scope() as session:
        artist = Artist(name="Artista de Teste")
        session.add(artist)
        session.flush()
        genre = Genre(name="Rock")
        session.add(genre)
        session.flush()
        cd = CD(identifier="CD-001", name="CD de Teste")
        session.add(cd)
        session.flush()
        album = Album(
            artist_id=artist.id, title="Álbum de Teste", release_year=1999,
            genre_id=genre.id, cd_id=cd.id,
        )
        session.add(album)
        session.flush()
        for track in range(1, 6):
            session.add(
                Song(
                    title=f"Música {track}", artist_id=artist.id,
                    album_id=album.id, genre_id=genre.id, cd_id=cd.id,
                    track_number=track, year=1999, duration_seconds=200,
                    format="MP3", bitrate=320,
                    media_type=SongMediaType.PHYSICAL.value,
                )
            )


def main() -> int:
    setup_logging(console=True)
    ensure_all_dirs()

    from app.database.connection import init_db

    init_db()
    _seed_data()

    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_SLUG)

    from app.ui import theme
    from app.ui.main_window import MainWindow

    theme.apply_theme(app, "dark")
    window = MainWindow()
    window.resize(1440, 900)
    window.show()

    errors: list[str] = []

    def _check() -> None:
        try:
            page = window._pages.get("dashboard")
            assert page is not None, "dashboard não carregado"
            cards = page._cards
            values = [c.value_label.text() for c in cards]
            assert values[0] == "5", f"esperava 5 músicas, veio {values[0]}"
            assert values[1] == "1", f"esperava 1 artista, veio {values[1]}"
            assert len(page._chart_genre.chart.data()) >= 1, "sem dados de gênero"
            # artistas (Etapa 7): grade com contagens
            window.navigate("artists")
            artists_page = window._pages.get("artists")
            assert artists_page is not None, "página de artistas não carregou"
            artists_page.refresh()
            assert len(artists_page._cards) == 1, (
                f"esperava 1 artista, veio {len(artists_page._cards)}"
            )
            assert artists_page._cards[0].song_count == 5, (
                f"esperava 5 músicas, veio {artists_page._cards[0].song_count}"
            )
            artists_page.open_artist(artists_page._cards[0].id)
            assert artists_page._stack.currentWidget() is artists_page._detail
            assert "5 música(s)" in artists_page._detail_meta.text()

            # álbuns (Etapa 7): grade + detalhe com faixas
            window.navigate("albums")
            albums_page = window._pages.get("albums")
            assert albums_page is not None, "página de álbuns não carregou"
            albums_page.refresh()
            assert len(albums_page._cards) == 1, (
                f"esperava 1 álbum, veio {len(albums_page._cards)}"
            )
            assert albums_page._cards[0].song_count == 5
            albums_page.open_album(albums_page._cards[0].id)
            assert albums_page._stack.currentWidget() is albums_page._detail
            assert albums_page._detail_tracks.count() == 5, (
                f"esperava 5 faixas, veio {albums_page._detail_tracks.count()}"
            )

            # enriquecimento online (Etapa 9): botões + serviço offline
            assert artists_page._btn_enrich.text() == "Buscar online"
            assert albums_page._btn_enrich.text() == "Buscar online"
            from app.services.enrichment_service import EnrichmentService

            missing = EnrichmentService().propose_album(999_999)
            assert not missing.has_fields, (
                "id inexistente não deveria gerar sugestões"
            )
            assert EnrichmentService().propose_artist(999_999).fields == []

            # CDs e HDs (Etapa 8): tabelas com contagens
            window.navigate("cds")
            cds_page = window._pages.get("cds")
            assert cds_page is not None, "página de CDs não carregou"
            cds_page.refresh()
            assert len(cds_page._model.rows) == 1, (
                f"esperava 1 CD, veio {len(cds_page._model.rows)}"
            )
            assert cds_page._model.rows[0].card.song_count == 5
            assert cds_page._model.rows[0].condition == "—"

            window.navigate("hard_drives")
            drives_page = window._pages.get("hard_drives")
            assert drives_page is not None, "página de HDs não carregou"
            drives_page.refresh()
            assert len(drives_page._model.rows) == 0
            assert drives_page._stack.currentWidget() is drives_page._empty

            # gêneros (Etapa 8b): tabela com contagem
            window.navigate("genres")
            genres_page = window._pages.get("genres")
            assert genres_page is not None, "página de gêneros não carregou"
            genres_page.refresh()
            assert len(genres_page._model.rows) == 1, (
                f"esperava 1 gênero, veio {len(genres_page._model.rows)}"
            )
            assert genres_page._model.rows[0].song_count == 5

            # relatórios (Etapa 8e): KPIs + relatório por artista
            window.navigate("reports")
            reports_page = window._pages.get("reports")
            assert reports_page is not None, "página de relatórios não carregou"
            reports_page.refresh()
            assert reports_page._kpis["songs"].text() == "5", (
                f"KPI de músicas: {reports_page._kpis['songs'].text()}"
            )
            assert reports_page._kpis["artists"].text() == "1"
            assert len(reports_page._model.rows) == 1
            assert reports_page._model.rows[0].label == "Artista de Teste"
            assert reports_page._model.rows[0].value == 5

            # configurações (Etapa 8d): valores carregados
            window.navigate("settings")
            settings_page = window._pages.get("settings")
            assert settings_page is not None, "página de configurações não carregou"
            settings_page.refresh()
            assert settings_page._page_size_combo.currentText() == "100"
            assert settings_page._theme_combo.currentData() in ("dark", "light")

            # biblioteca: carrega, pagina e alterna visões
            window.navigate("library")
            lib = window._pages.get("library")
            assert lib is not None, "biblioteca não carregada"
            lib.refresh()  # carga síncrona para o teste
            assert lib._table_model.rowCount() == 5, (
                f"esperava 5 linhas, veio {lib._table_model.rowCount()}"
            )
            assert lib._pagination._total == 5, "paginação com total errado"
            lib.set_view_mode("list")
            lib.set_view_mode("cards")
            lib.set_view_mode("table")

            # import/export (Etapa 10): botões presentes
            assert lib._import_button.text() == "Importar"
            assert lib._export_button.text() == "Exportar"

            # seleção múltipla + favoritar em lote (Etapa 5)
            from PySide6.QtCore import QItemSelectionModel as _QISM

            selection = lib._table.selectionModel()
            for row in (0, 2):
                selection.select(
                    lib._table.model().index(row, 0),
                    _QISM.SelectionFlag.Select | _QISM.SelectionFlag.Rows,
                )
            selected = lib._selected_song_ids()
            assert len(selected) == 2, f"esperava 2 selecionadas, veio {selected}"
            lib._apply_favorite(selected, True)
            from app.database.connection import session_scope as _scope

            with _scope() as s:
                from app.database.models import Song as _Song

                favorited = [s.get(_Song, i).favorite for i in selected]
            assert all(favorited), f"favorito não gravou: {favorited}"

            # favoritos (Etapa 8c): 2 músicas marcadas aparecem na página
            window.navigate("favorites")
            fav = window._pages.get("favorites")
            assert fav is not None, "página de favoritos não carregou"
            fav.refresh()
            assert len(fav._model.rows) == 2, (
                f"esperava 2 favoritos, veio {len(fav._model.rows)}"
            )
            fav._type_combo.setCurrentIndex(1)  # artistas
            fav.refresh()
            assert len(fav._model.rows) == 0, "nenhum artista favorito no seed"

            window.navigate("library")
            lib = window._pages["library"]

            lib._search_edit.setText("Música 3")
            # busca com debounce (280ms) + recarga
            QTimer.singleShot(900, _after_search)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"FALHA: {exc}")
            window.close()
            app.quit()

    def _after_search() -> None:
        try:
            lib = window._pages["library"]
            total = lib._pagination._total
            assert total == 1, f"busca 'Música 3' deveria achar 1, achou {total}"
            lib.clear_filters()
            window.apply_theme("light", persist=False)
            window.apply_theme("dark", persist=False)
            QTimer.singleShot(700, _capture)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"FALHA: {exc}")
            window.close()
            app.quit()

    def _capture() -> None:
        try:
            out = Path(__file__).with_name("smoke_preview.png")
            window.grab().save(str(out))
            print(f"OK — captura em {out}")
            # captura também a biblioteca (visão de tabela)
            window.navigate("library")
            QTimer.singleShot(400, _capture_library)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"FALHA na captura: {exc}")
            window.close()
            app.quit()

    def _capture_library() -> None:
        try:
            out = Path(__file__).with_name("smoke_library.png")
            window.grab().save(str(out))
            print(f"OK — captura em {out}")
            # diálogo de edição (Etapa 5) com dados preenchidos
            from app.ui.dialogs.song_dialog import SongDialog

            dialog = SongDialog(window, song_id=1)
            dialog.show()
            QTimer.singleShot(500, lambda: _capture_dialog(dialog))
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"FALHA na captura: {exc}")
            window.close()
            app.quit()

    def _capture_dialog(dialog) -> None:
        try:
            assert dialog._title.text(), "diálogo sem título pré-preenchido"
            out = Path(__file__).with_name("smoke_dialog.png")
            dialog.grab().save(str(out))
            print(f"OK — captura em {out}")
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            print(f"FALHA na captura do diálogo: {exc}")
        dialog.close()
        window.close()
        app.quit()

    QTimer.singleShot(1200, _check)
    app.exec()

    # limpeza
    import shutil

    shutil.rmtree(_TMP, ignore_errors=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
