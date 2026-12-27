"""Diálogo de cadastro/edição de álbum.

- título e artista obrigatórios (artista é criado se não existir);
- ano, gravadora, gênero, CD de origem, descrição e observações;
- cria (``album_id=None``) ou edita um álbum existente.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...database.connection import session_scope
from ...database.models import Album
from ...repositories.catalog_repository import CatalogRepository
from ...services.music_service import MusicService, ValidationError

logger = logging.getLogger(__name__)


class AlbumDialog(QDialog):
    """Formulário de criação/edição de álbum."""

    def __init__(self, window, album_id: int | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._album_id = album_id
        self._service = MusicService()

        self.setWindowTitle("Editar álbum" if album_id else "Novo álbum")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()
        self._load_catalog()
        if album_id is not None:
            self._load(album_id)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)

        self._title = QLineEdit()
        self._title.setPlaceholderText("Título do álbum *")
        form.addRow("Título *", self._title)

        self._artist = QComboBox()
        self._artist.setEditable(True)
        self._artist.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._artist.lineEdit().setPlaceholderText("Artista *")
        form.addRow("Artista *", self._artist)

        box = QHBoxLayout()
        self._year = QSpinBox()
        self._year.setRange(0, 3000)
        self._year.setSpecialValueText("—")
        self._year.setFixedWidth(130)
        self._label = QLineEdit()
        self._label.setPlaceholderText("Gravadora")
        box.addWidget(self._year)
        box.addWidget(self._label, 1)
        form.addRow("Ano / Gravadora", box)

        box2 = QHBoxLayout()
        self._genre = QComboBox()
        self._genre.setEditable(True)
        self._genre.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._genre.lineEdit().setPlaceholderText("Gênero (opcional)")
        self._cd = QComboBox()
        self._cd.addItem("(nenhum)", None)
        self._cd.setMinimumWidth(180)
        box2.addWidget(self._genre, 1)
        box2.addWidget(self._cd)
        form.addRow("Gênero / CD", box2)

        self._description = QPlainTextEdit()
        self._description.setPlaceholderText("Descrição do álbum (opcional)")
        self._description.setFixedHeight(90)
        form.addRow("Descrição", self._description)

        self._notes = QPlainTextEdit()
        self._notes.setPlaceholderText("Observações (opcional)")
        self._notes.setFixedHeight(60)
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

    def _load_catalog(self) -> None:
        with session_scope() as session:
            catalog = CatalogRepository(session)
            artists = [o.label for o in catalog.artists()]
            genres = [o.label for o in catalog.genres()]
            cds = catalog.cds()

        self._artist.addItems(artists)
        self._genre.addItems(genres)
        for option in cds:
            self._cd.addItem(option.label, option.id)

    def _load(self, album_id: int) -> None:
        with session_scope() as session:
            album = session.get(Album, album_id)
            if album is None:
                QMessageBox.warning(self, "Álbum", "Registro não encontrado.")
                self.reject()
                return
            self._title.setText(album.title)
            self._artist.setCurrentText(
                album.artist.name if album.artist else ""
            )
            self._year.setValue(album.release_year or 0)
            self._label.setText(album.label or "")
            self._genre.setCurrentText(album.genre.name if album.genre else "")
            index = self._cd.findData(album.cd_id)
            if index >= 0:
                self._cd.setCurrentIndex(index)
            self._description.setPlainText(album.description or "")
            self._notes.setPlainText(album.notes or "")

    def _save(self) -> None:
        data = {
            "title": self._title.text(),
            "artist_name": self._artist.currentText(),
            "release_year": self._year.value() or None,
            "label": self._label.text(),
            "genre_name": self._genre.currentText(),
            "cd_id": self._cd.currentData(),
            "description": self._description.toPlainText(),
            "notes": self._notes.toPlainText(),
        }
        try:
            if self._album_id is not None:
                self._service.update_album(self._album_id, data)
                message = "Álbum atualizado"
            else:
                self._album_id = self._service.create_album(data)
                message = "Álbum cadastrado"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar álbum")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()

    def album_id(self) -> int | None:
        return self._album_id
