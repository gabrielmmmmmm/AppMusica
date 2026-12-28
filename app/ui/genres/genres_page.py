"""Página de gêneros: tabela com contagem de músicas e CRUD.

- cria, renomeia e exclui gêneros (exclusão desvincula as músicas,
  nunca as exclui);
- busca instantânea e menu de contexto;
- ação "ver músicas" leva à biblioteca já filtrada pelo gênero.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ...database.connection import session_scope
from ...database.models import Genre
from ...services.music_service import MusicService, ValidationError
from .. import icons
from ..storage.table_page import Column, EntityTablePage

logger = logging.getLogger(__name__)


class GenreDialog(QDialog):
    """Formulário de criação/edição de gênero (nome único)."""

    def __init__(self, window, genre_id: int | None = None, parent=None):
        super().__init__(parent or window)
        self._window = window
        self._genre_id = genre_id
        self._service = MusicService()

        self.setWindowTitle("Editar gênero" if genre_id else "Novo gênero")
        self.setMinimumWidth(420)
        self.setModal(True)

        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._name = QLineEdit()
        self._name.setPlaceholderText("Nome do gênero *")
        form.addRow("Nome *", self._name)
        root.addLayout(form)

        hint = QLabel("Gêneros são compartilhados por toda a coleção.")
        hint.setObjectName("pageSubtitle")
        root.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        if genre_id is not None:
            with session_scope() as session:
                genre = session.get(Genre, genre_id)
                if genre is not None:
                    self._name.setText(genre.name)

    def _save(self) -> None:
        try:
            if self._genre_id is not None:
                self._service.update_genre(self._genre_id, self._name.text())
                message = "Gênero atualizado"
            else:
                self._genre_id = self._service.create_genre(self._name.text())
                message = "Gênero cadastrado"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar gênero")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()


class GenresPage(EntityTablePage):
    """Visão de gêneros da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(
            window,
            title="Gêneros",
            subtitle="Gêneros musicais da coleção",
            columns=[
                Column("name", "Gênero", width=320),
                Column("song_count", "Músicas", Qt.AlignmentFlag.AlignCenter, 110),
            ],
            search_placeholder="Buscar gênero pelo nome…",
            rows_provider=self._rows,
            unit="gênero(s)",
            parent=parent,
        )
        self._service = MusicService()

        self._new_button = QPushButton("Novo gênero")
        self._new_button.setObjectName("primary")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self._new_genre)
        self.set_primary_button(self._new_button)

        self._table.doubleClicked.connect(lambda _i: self._edit_current())

    def _rows(self, text: str):
        from ...repositories.catalog_repository import CatalogRepository

        with session_scope() as session:
            return CatalogRepository(session).genre_cards(text)

    # ------------------------------------------------------------ ações

    def _new_genre(self) -> None:
        dialog = GenreDialog(self._window, genre_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("genres")

    def _edit_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        dialog = GenreDialog(self._window, genre_id=row.id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("genres")

    def _songs_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(genre_id=row.id, text="")

    def _delete_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        answer = QMessageBox.warning(
            self,
            "Excluir gênero",
            f"Excluir o gênero “{row.name}” da coleção?\n\n"
            "As músicas vinculadas NÃO serão excluídas — apenas o vínculo "
            "com o gênero será desligado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            unlinked = self._service.delete_genre(row.id)
            self._window.show_message(
                f"Gênero excluído ({unlinked} música(s) mantidas)"
            )
            self._window.notify_data_changed("genres")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao excluir gênero")
            self._window.show_message("Erro ao excluir o gênero", 4000)

    # ------------------------------------------------------------ extras

    def _fill_context_menu(self, menu, add, row) -> None:
        add("Renomear…", "edit", self._edit_current)
        add("Ver músicas", "music", self._songs_current)
        menu.addSeparator()
        add("Excluir…", "trash", self._delete_current)

    def _on_theme_changed(self) -> None:
        super()._on_theme_changed()
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
