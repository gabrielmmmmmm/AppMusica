"""Página de favoritos: músicas, artistas, álbuns, CDs e HDs marcados.

- seletor de tipo de entidade no cabeçalho (colunas mudam conforme o tipo);
- busca instantânea, ordenação por coluna e menu de contexto;
- "Abrir" leva à página/registro correspondente; "Remover dos favoritos"
  desmarca sem excluir nada.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from ...database.connection import session_scope
from ...repositories.catalog_repository import CatalogRepository
from ...repositories.song_repository import SongFilters, SongRepository
from ...services.music_service import MusicService
from ...services.storage_service import StorageService
from ...utils.formatters import format_duration
from ..storage.table_page import Column, EntityTablePage

logger = logging.getLogger(__name__)

CONDITION_LABELS = {
    None: "—",
    "NEW": "Novo",
    "GOOD": "Bom",
    "FAIR": "Regular",
    "POOR": "Ruim",
    "DAMAGED": "Danificado",
}

DRIVE_TYPE_LABELS = {
    None: "—",
    "HDD": "HD interno",
    "SSD": "SSD",
    "EXTERNAL": "Externo",
}

MUSIC_COLUMNS = [
    Column("title", "Título", width=260),
    Column("artist_name", "Artista", width=180),
    Column("album_title", "Álbum", width=200),
    Column("year", "Ano", Qt.AlignmentFlag.AlignCenter, 70),
    Column("duration", "Duração", Qt.AlignmentFlag.AlignCenter, 90),
    Column("format", "Formato", Qt.AlignmentFlag.AlignCenter, 90),
]

ARTIST_COLUMNS = [
    Column("name", "Artista", width=260),
    Column("country", "País", width=140),
    Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 100),
    Column("album_count", "Álbuns", Qt.AlignmentFlag.AlignCenter, 100),
]

ALBUM_COLUMNS = [
    Column("title", "Álbum", width=260),
    Column("artist_name", "Artista", width=180),
    Column("release_year", "Ano", Qt.AlignmentFlag.AlignCenter, 70),
    Column("genre_name", "Gênero", width=140),
    Column("song_count", "Faixas", Qt.AlignmentFlag.AlignCenter, 90),
]

CD_COLUMNS = [
    Column("identifier", "Identificador", width=140),
    Column("name", "Nome", width=200),
    Column("artist_name", "Artista", width=170),
    Column("condition", "Estado", width=110),
    Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 90),
]

DRIVE_COLUMNS = [
    Column("identifier", "Identificador", width=140),
    Column("name", "Nome", width=200),
    Column("brand", "Marca", width=130),
    Column("capacity", "Capacidade", Qt.AlignmentFlag.AlignCenter, 120),
    Column("type_label", "Tipo", width=120),
    Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 90),
]

# (chave, rótulo, colunas, unidade)
FAVORITE_TYPES = [
    ("songs", "Músicas", MUSIC_COLUMNS, "música(s)"),
    ("artists", "Artistas", ARTIST_COLUMNS, "artista(s)"),
    ("albums", "Álbuns", ALBUM_COLUMNS, "álbum(ns)"),
    ("cds", "CDs", CD_COLUMNS, "CD(s)"),
    ("hard_drives", "HDs", DRIVE_COLUMNS, "HD(s)"),
]

# atributos usados na busca textual da página
_HAYSTACK_ATTRS = (
    "title", "name", "artist_name", "album_title", "country",
    "brand", "identifier", "genre_name", "format",
)


def _haystack(row) -> str:
    """Texto concatenado dos campos pesquisáveis da linha."""
    parts = [
        str(value)
        for attr in _HAYSTACK_ATTRS
        for value in (getattr(row, attr, None),)
        if value
    ]
    return " ".join(parts).lower()


class _SongFavRow:
    """Adapter: formata a duração da música favorita."""

    __slots__ = ("row",)

    def __init__(self, row):
        self.row = row

    def __getattr__(self, name: str):
        if name == "duration":
            return format_duration(self.row.duration_seconds)
        return getattr(self.row, name)


class _CdFavRow:
    """Adapter: traduz a condição do CD."""

    __slots__ = ("row",)

    def __init__(self, row):
        self.row = row

    def __getattr__(self, name: str):
        if name == "condition":
            return CONDITION_LABELS.get(self.row.condition, self.row.condition or "")
        return getattr(self.row, name)


class _DriveFavRow:
    """Adapter: capacidade formatada + tipo traduzido."""

    __slots__ = ("row",)

    def __init__(self, row):
        self.row = row

    def __getattr__(self, name: str):
        if name == "capacity":
            gb = self.row.capacity_gb
            return f"{gb:,}".replace(",", ".") + " GB" if gb else "—"
        if name == "type_label":
            return DRIVE_TYPE_LABELS.get(self.row.type, self.row.type or "—")
        return getattr(self.row, name)


class FavoritesPage(EntityTablePage):
    """Visão consolidada dos favoritos da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(
            window,
            title="Favoritos",
            subtitle="Itens marcados como favoritos",
            columns=MUSIC_COLUMNS,
            search_placeholder="Buscar entre os favoritos…",
            rows_provider=self._rows,
            unit="favorito(s)",
            parent=parent,
        )
        self._type = "songs"
        self._music = MusicService()
        self._storage = StorageService()

        self._type_combo = QComboBox()
        for key, label, _columns, _unit in FAVORITE_TYPES:
            self._type_combo.addItem(label, key)
        self._type_combo.setMinimumWidth(150)
        self._type_combo.setToolTip("Tipo de favorito exibido")
        self._type_combo.currentIndexChanged.connect(self._on_type_changed)
        self.add_header_widget(self._type_combo, index=2)

        self._table.doubleClicked.connect(lambda _i: self._open_current())

    # ------------------------------------------------------------ dados

    def _rows(self, text: str):
        needle = (text or "").strip().lower()
        with session_scope() as session:
            if self._type == "songs":
                filters = SongFilters(favorite=True, limit=100_000)
                rows = SongRepository(session).page(filters)
                rows = [_SongFavRow(r) for r in rows]
            elif self._type == "artists":
                rows = [r for r in CatalogRepository(session).artist_cards()
                        if r.favorite]
            elif self._type == "albums":
                rows = [r for r in CatalogRepository(session).album_cards()
                        if r.favorite]
            elif self._type == "cds":
                rows = [_CdFavRow(r) for r in
                        self._storage.cd_cards() if r.favorite]
            else:
                rows = [_DriveFavRow(r) for r in
                        self._storage.drive_cards() if r.favorite]

        if not needle:
            return rows
        return [row for row in rows if needle in _haystack(row)]

    def _on_type_changed(self, index: int) -> None:
        key = self._type_combo.itemData(index)
        if key is None or key == self._type:
            return
        self._type = key
        for tkey, _label, columns, _unit in FAVORITE_TYPES:
            if tkey == key:
                self.set_columns(columns)
                break
        self._search_edit.clear()
        self._text = ""
        self.refresh()

    def refresh(self) -> None:
        self._unit = self._unit_for(self._type)
        super().refresh()

    @staticmethod
    def _unit_for(type_key: str) -> str:
        for tkey, _label, _columns, unit in FAVORITE_TYPES:
            if tkey == type_key:
                return unit
        return "favorito(s)"

    # ------------------------------------------------------------ ações

    def _open_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        window = self._window
        if self._type == "songs":
            window.navigate("library")
            page = window._pages.get("library")
            if page is not None:
                page.apply_filters(favorite=True, text="")
        elif self._type == "artists":
            window.navigate("artists")
            page = window._pages.get("artists")
            if page is not None and hasattr(page, "open_artist"):
                page.open_artist(row.id)
        elif self._type == "albums":
            window.navigate("albums")
            page = window._pages.get("albums")
            if page is not None:
                page.open_album(row.id)
        elif self._type == "cds":
            window.navigate("cds")
        else:
            window.navigate("hard_drives")

    def _unfavorite_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        try:
            if self._type == "songs":
                self._music.set_favorite([row.id], False)
            elif self._type == "artists":
                self._music.set_artist_favorite(row.id, False)
            elif self._type == "albums":
                self._music.set_album_favorite(row.id, False)
            elif self._type == "cds":
                self._storage.set_cd_favorite(row.id, False)
            else:
                self._storage.set_drive_favorite(row.id, False)
            self._window.show_message("Removido dos favoritos")
            self._window.notify_data_changed("favorites")
            self.refresh()
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao remover favorito")
            self._window.show_message("Erro ao remover o favorito", 4000)

    def _fill_context_menu(self, menu, add, row) -> None:
        add("Abrir", "external", self._open_current)
        add("Remover dos favoritos", "star", self._unfavorite_current)
