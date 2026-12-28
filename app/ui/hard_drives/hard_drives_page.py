"""Página de HDs: tabela com busca, ações e capacidade/localização."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from ...services.storage_service import DriveCard, StorageService
from .. import icons
from ..storage.table_page import Column, EntityTablePage

logger = logging.getLogger(__name__)

DRIVE_TYPE_LABELS = {
    None: "—",
    "HDD": "HD interno",
    "SSD": "SSD",
    "EXTERNAL": "Externo",
}


class _DriveRow:
    """Adapter: expõe ``type_label`` amigável para a tabela."""

    __slots__ = ("card", "type_label")

    def __init__(self, card: DriveCard, type_label: str):
        self.card = card
        self.type_label = type_label

    def __getattr__(self, name: str):
        if name == "capacity":
            gb = self.card.capacity_gb
            return f"{gb:,}".replace(",", ".") + " GB" if gb else "—"
        return getattr(self.card, name)


class HardDrivesPage(EntityTablePage):
    """Visão de discos rígidos da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(
            window,
            title="HDs",
            subtitle="Discos rígidos cadastrados na coleção",
            columns=[
                Column("identifier", "Identificador", width=130),
                Column("name", "Nome", width=200),
                Column("brand", "Marca", width=120),
                Column("capacity", "Capacidade", Qt.AlignmentFlag.AlignCenter, 110),
                Column("type_label", "Tipo", width=110),
                Column("location", "Local", width=160),
                Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 80),
            ],
            search_placeholder="Buscar HD por identificador, nome, marca ou local…",
            rows_provider=self._rows,
            unit="HD(s)",
            parent=parent,
        )
        self._service = StorageService()

        self._new_button = QPushButton("Novo HD")
        self._new_button.setObjectName("primary")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self._new_drive)
        self.set_primary_button(self._new_button)

        self._table.doubleClicked.connect(lambda _i: self._edit_current())

    def _rows(self, text: str):
        cards = self._service.drive_cards(text)
        return [
            _DriveRow(c, DRIVE_TYPE_LABELS.get(c.type, c.type or "—"))
            for c in cards
        ]

    # ------------------------------------------------------------ ações

    def _new_drive(self) -> None:
        from ..dialogs.storage_dialogs import DriveDialog

        dialog = DriveDialog(self._window, drive_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("hard_drives")

    def _edit_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        from ..dialogs.storage_dialogs import DriveDialog

        dialog = DriveDialog(self._window, drive_id=row.card.id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("hard_drives")

    def _favorite_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        card: DriveCard = row.card
        self._service.set_drive_favorite(card.id, not card.favorite)
        self._window.show_message(
            "HD favoritado" if not card.favorite
            else "HD removido dos favoritos"
        )
        self._window.notify_data_changed("hard_drives")

    def _songs_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(hard_drive_id=row.card.id, text="")

    def _delete_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        card: DriveCard = row.card
        answer = QMessageBox.warning(
            self,
            "Excluir HD",
            f"Excluir o HD “{card.name}” ({card.identifier}) da coleção?\n\n"
            "As músicas vinculadas NÃO serão excluídas — apenas o vínculo "
            "com o HD será desligado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            unlinked = self._service.delete_drive(card.id)
            self._window.show_message(
                f"HD excluído ({unlinked} música(s) mantidas)"
            )
            self._window.notify_data_changed("hard_drives")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao excluir HD")
            self._window.show_message("Erro ao excluir o HD", 4000)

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
