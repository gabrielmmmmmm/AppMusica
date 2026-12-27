"""Diálogo de cadastro/edição de artista.

- nome obrigatório (único, sem distinção de acento/caixa);
- país, ano de formação, biografia e observações;
- cria (``artist_id=None``) ou edita um artista existente.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...database.connection import session_scope
from ...database.models import Artist
from ...services.music_service import MusicService, ValidationError

logger = logging.getLogger(__name__)


class ArtistDialog(QDialog):
    """Formulário de criação/edição de artista."""

    def __init__(self, window, artist_id: int | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._artist_id = artist_id
        self._service = MusicService()

        self.setWindowTitle("Editar artista" if artist_id else "Novo artista")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()
        if artist_id is not None:
            self._load(artist_id)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)

        self._name = QLineEdit()
        self._name.setPlaceholderText("Nome do artista *")
        form.addRow("Nome *", self._name)

        self._country = QLineEdit()
        self._country.setPlaceholderText("Ex.: Brasil")
        form.addRow("País", self._country)

        self._formation = QSpinBox()
        self._formation.setRange(0, 3000)
        self._formation.setSpecialValueText("—")
        self._formation.setFixedWidth(140)
        form.addRow("Ano de formação", self._formation)

        self._biography = QPlainTextEdit()
        self._biography.setPlaceholderText(
            "Biografia (preenchida manualmente ou pela Etapa 9 — enriquecimento online)"
        )
        self._biography.setFixedHeight(140)
        form.addRow("Biografia", self._biography)

        self._notes = QPlainTextEdit()
        self._notes.setPlaceholderText("Observações (opcional)")
        self._notes.setFixedHeight(70)
        form.addRow("Observações", self._notes)

        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _load(self, artist_id: int) -> None:
        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            if artist is None:
                QMessageBox.warning(self, "Artista", "Registro não encontrado.")
                self.reject()
                return
            self._name.setText(artist.name)
            self._country.setText(artist.country or "")
            self._formation.setValue(artist.formation_year or 0)
            self._biography.setPlainText(artist.biography or "")
            self._notes.setPlainText(artist.notes or "")

    def _save(self) -> None:
        try:
            if self._artist_id is not None:
                self._service.update_artist(
                    self._artist_id,
                    {
                        "name": self._name.text(),
                        "country": self._country.text(),
                        "formation_year": self._formation.value() or None,
                        "biography": self._biography.toPlainText(),
                        "notes": self._notes.toPlainText(),
                    },
                )
                message = "Artista atualizado"
            else:
                self._artist_id = self._service.create_artist(
                    self._name.text(),
                    country=self._country.text(),
                    formation_year=self._formation.value() or None,
                    biography=self._biography.toPlainText(),
                    notes=self._notes.toPlainText(),
                )
                message = "Artista cadastrado"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar artista")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()

    def artist_id(self) -> int | None:
        return self._artist_id
