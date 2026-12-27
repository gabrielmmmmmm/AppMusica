"""Barra de filtros avançados da biblioteca.

Combos combinados (artista, álbum, gênero, mídia, ano, favoritos) +
buscas salvas (salvar/carregar/excluir). Emite ``filters_applied`` com
o dicionário de filtros pronto para ``LibraryPage.apply_filters``.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from ...database.connection import session_scope
from ...repositories.catalog_repository import CatalogRepository
from ...repositories.song_repository import SongFilters
from ...services.search_service import SearchService
from .. import icons, theme

logger = logging.getLogger(__name__)


class FilterBar(QWidget):
    """Linha de filtros combinados + buscas salvas."""

    filters_applied = Signal(dict)   # filtros prontos (SongFilters kwargs)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._search = SearchService()
        self._loading = False
        # fornece o snapshot COMPLETO dos filtros (definido pela página)
        self.filters_provider = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        icon = lambda name: icons.icon(name, theme.color("text_muted"), 14)  # noqa: E731

        self._artist = self._combo("Todos os artistas")
        self._album = self._combo("Todos os álbuns")
        self._genre = self._combo("Todos os gêneros")

        self._media = QComboBox()
        self._media.addItem("Toda mídia", None)
        self._media.addItem("HD / digital", "DIGITAL")
        self._media.addItem("CD / física", "PHYSICAL")
        self._media.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )

        self._year = self._combo("Todos os anos")

        self._favorite = QComboBox()
        self._favorite.addItem("Favoritos e não favoritos", None)
        self._favorite.addItem("Só favoritos", True)
        self._favorite.addItem("Só não favoritos", False)

        for widget in (self._artist, self._album, self._genre,
                       self._media, self._year, self._favorite):
            widget.setMinimumWidth(150)
            widget.currentIndexChanged.connect(self._emit_filters)
            layout.addWidget(widget)

        # --- buscas salvas ---
        self._saved = QComboBox()
        self._saved.setMinimumWidth(170)
        self._saved.setToolTip("Buscas salvas (carregar)")
        self._saved.currentIndexChanged.connect(self._load_saved)
        layout.addWidget(self._saved)

        self._save_button = QPushButton("Salvar busca")
        self._save_button.setIcon(icon("save"))
        self._save_button.setToolTip("Salvar os filtros atuais com um nome")
        self._save_button.clicked.connect(self._save_current)
        layout.addWidget(self._save_button)

        self._delete_button = QPushButton()
        self._delete_button.setObjectName("iconButton")
        self._delete_button.setIcon(icon("trash"))
        self._delete_button.setFixedSize(34, 34)
        self._delete_button.setToolTip("Excluir a busca salva selecionada")
        self._delete_button.clicked.connect(self._delete_selected)
        layout.addWidget(self._delete_button)

        layout.addStretch(1)

        self._clear_button = QPushButton("Limpar filtros")
        self._clear_button.setObjectName("ghost")
        self._clear_button.setIcon(icon("close"))
        self._clear_button.clicked.connect(self.clear_all)
        layout.addWidget(self._clear_button)

        self._load_catalog()
        self._reload_saved()

    # ------------------------------------------------------------ construção

    @staticmethod
    def _combo(placeholder: str) -> QComboBox:
        combo = QComboBox()
        combo.addItem(placeholder, None)
        combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        return combo

    def _load_catalog(self) -> None:
        with session_scope() as session:
            catalog = CatalogRepository(session)
            artists = catalog.artists()
            albums = catalog.albums()
            genres = catalog.genres()
            years = []  # preenchido abaixo pelo repositório de músicas

        from ...repositories.song_repository import SongRepository

        with session_scope() as session:
            years = SongRepository(session).years()

        self._fill(self._artist, [(o.id, o.label) for o in artists])
        self._fill(self._album, [(o.id, o.label) for o in albums])
        self._fill(self._genre, [(o.id, o.label) for o in genres])
        self._fill(self._year, [(y, str(y)) for y in years])

    @staticmethod
    def _fill(combo: QComboBox, items: list[tuple[int, str]]) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        while combo.count() > 1:
            combo.removeItem(1)
        for value, label in items:
            combo.addItem(label, value)
        index = combo.findData(current)
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    # ------------------------------------------------------------ filtros

    def current_filters(self) -> dict:
        """Dicionário de filtros ativos (apenas campos preenchidos)."""
        data: dict = {}
        if (value := self._artist.currentData()) is not None:
            data["artist_id"] = value
        if (value := self._album.currentData()) is not None:
            data["album_id"] = value
        if (value := self._genre.currentData()) is not None:
            data["genre_id"] = value
        if (value := self._media.currentData()) is not None:
            data["media_type"] = value
        if (value := self._year.currentData()) is not None:
            data["year"] = value
        if (value := self._favorite.currentData()) is not None:
            data["favorite"] = value
        return data

    def _emit_filters(self) -> None:
        if not self._loading:
            self.filters_applied.emit(self.current_filters())

    def apply_to(self, filters: SongFilters) -> None:
        """Sincroniza os combos com um objeto SongFilters (após limpar)."""
        self._loading = True
        try:
            self._set(self._artist, filters.artist_id)
            self._set(self._album, filters.album_id)
            self._set(self._genre, filters.genre_id)
            self._set(self._media, filters.media_type)
            self._set(self._year, filters.year)
            self._set(self._favorite, filters.favorite)
        finally:
            self._loading = False

    @staticmethod
    def _set(combo: QComboBox, value) -> None:  # noqa: ANN001
        index = combo.findData(value)
        combo.setCurrentIndex(0 if index < 0 else index)

    def clear_all(self) -> None:
        self.apply_to(SongFilters())
        self._emit_filters()

    def refresh_options(self) -> None:
        """Recarrega as opções dos combos (após cadastros novos)."""
        self._load_catalog()
        self._reload_saved()

    # ------------------------------------------------------------ buscas salvas

    def _reload_saved(self) -> None:
        self._loading = True
        try:
            self._saved.clear()
            self._saved.addItem("Buscas salvas…", None)
            try:
                for _id, name, _query in self._search.saved_searches():
                    self._saved.addItem(name, _id)
            except Exception:  # noqa: BLE001
                logger.exception("Falha ao listar buscas salvas")
        finally:
            self._loading = False

    def _load_saved(self, index: int) -> None:
        if self._loading or index <= 0:
            return
        search_id = self._saved.itemData(index)
        try:
            for _sid, name, query in self._search.saved_searches():
                if _sid == search_id:
                    self.apply_to(SongFilters.from_dict(query))
                    # emite o dicionário COMPLETO salvo (inclui texto etc.)
                    self.filters_applied.emit(dict(query))
                    return
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar busca salva")
        self._saved.setCurrentIndex(0)

    def _save_current(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(
            self, "Salvar busca", "Nome da busca:",
            QLineEdit.EchoMode.Normal,
            self._saved.currentText() if self._saved.currentIndex() > 0 else "",
        )
        if not ok or not name.strip():
            return
        try:
            data = (
                self.filters_provider()
                if callable(self.filters_provider)
                else self.current_filters()
            )
            self._search.save_search(name, data)
            self._reload_saved()
            index = self._saved.findText(name.strip())
            if index >= 0:
                self._saved.setCurrentIndex(index)
            self.window().show_message(f"Busca salva: {name.strip()}")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar busca")
            self.window().show_message(f"Erro ao salvar busca: {exc}", 4000)

    def _delete_selected(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        index = self._saved.currentIndex()
        if index <= 0:
            QMessageBox.information(
                self, "Buscas salvas",
                "Selecione uma busca salva para excluir.",
            )
            return
        name = self._saved.itemText(index)
        search_id = self._saved.itemData(index)
        answer = QMessageBox.question(
            self, "Excluir busca salva",
            f"Excluir a busca salva “{name}”?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._search.delete_search(int(search_id))
            self._reload_saved()
            self.window().show_message(f"Busca excluída: {name}")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao excluir busca salva")
            self.window().show_message("Erro ao excluir a busca", 4000)

    # ------------------------------------------------------------ tema

    def refresh_icons(self) -> None:
        """Recolore os ícones após troca de tema."""
        muted = theme.color("text_muted")
        self._save_button.setIcon(icons.icon("save", muted, 14))
        self._delete_button.setIcon(icons.icon("trash", muted, 14))
        self._clear_button.setIcon(icons.icon("close", muted, 14))
