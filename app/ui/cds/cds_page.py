"""Página de CDs: tabela com busca, ações e localização física."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from ...services.music_service import ValidationError
from ...services.storage_service import CdCard, StorageService
from .. import icons, theme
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


class CdsPage(EntityTablePage):
    """Visão de CDs da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(
            window,
            title="CDs",
            subtitle="CDs cadastrados na coleção",
            columns=[
                Column("identifier", "Identificador", width=130),
                Column("name", "Nome", width=200),
                Column("artist_name", "Artista", width=170),
                Column("year", "Ano", Qt.AlignmentFlag.AlignCenter, 70),
                Column("track_count", "Faixas", Qt.AlignmentFlag.AlignCenter, 70),
                Column("condition", "Estado", width=100),
                Column("location", "Local", width=150),
                Column("shelf", "Estante", width=90),
                Column("drawer", "Gaveta", width=90),
                Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 80),
            ],
            search_placeholder="Buscar CD por identificador, nome, artista ou local…",
            rows_provider=self._rows,
            unit="CD(s)",
            parent=parent,
        )
        self._service = StorageService()

        self._new_button = QPushButton("Novo CD")
        self._new_button.setObjectName("primary")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self._new_cd)
        self.set_primary_button(self._new_button)

        self._table.doubleClicked.connect(lambda _i: self._edit_current())

    def _rows(self, text: str):
        cards = self._service.cd_cards(text)
        # rótulo amigável de condição
        return [
            _CdRow(c, CONDITION_LABELS.get(c.condition, c.condition or ""))
            for c in cards
        ]

    # ------------------------------------------------------------ ações

    def _new_cd(self) -> None:
        from ..dialogs.storage_dialogs import CdDialog

        dialog = CdDialog(self._window, cd_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("cds")

    def _edit_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        from ..dialogs.storage_dialogs import CdDialog

        dialog = CdDialog(self._window, cd_id=row.card.id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("cds")

    def _favorite_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        card: CdCard = row.card
        self._service.set_cd_favorite(card.id, not card.favorite)
        self._window.show_message(
            "CD favoritado" if not card.favorite
            else "CD removido dos favoritos"
        )
        self._window.notify_data_changed("cds")

    def _songs_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(cd_id=row.card.id, text="")

    def _delete_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        card: CdCard = row.card
        answer = QMessageBox.warning(
            self,
            "Excluir CD",
            f"Excluir o CD “{card.identifier}” da coleção?\n\n"
            "As músicas e álbuns vinculados NÃO serão excluídos — apenas "
            "o vínculo com o CD será desligado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            unlinked = self._service.delete_cd(card.id)
            self._window.show_message(
                f"CD excluído ({unlinked} música(s) mantidas)"
            )
            self._window.notify_data_changed("cds")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao excluir CD")
            self._window.show_message("Erro ao excluir o CD", 4000)

    # ------------------------------------------------------------ extras

    def _fill_context_menu(self, menu, add, row) -> None:
        add("Editar…", "edit", self._edit_current)
        add(
            "Remover dos favoritos" if row.card.favorite else "Favoritar",
            "star",
            self._favorite_current,
        )
        add("Ver músicas", "music", self._songs_current)
        menu.addSeparator()
        add("Excluir…", "trash", self._delete_current)

    def _on_theme_changed(self) -> None:
        super()._on_theme_changed()
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))


class _CdRow:
    """Adapter: expõe ``condition`` já traduzido para a tabela."""

    __slots__ = ("card", "condition")

    def __init__(self, card: CdCard, condition_label: str):
        self.card = card
        self.condition = condition_label

    def __getattr__(self, name: str):
        if name == "condition":
            return self.condition
        return getattr(self.card, name)
