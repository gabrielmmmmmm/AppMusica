"""Diálogos de cadastro/edição de CDs e discos rígidos (HDs).

- CD: identificador obrigatório e único; artista, ano, faixas, condição
  física e localização (local/estante/gaveta/caixa);
- HD: identificador e nome obrigatórios; marca, capacidade, tipo e local;
- ambos criam (``id=None``) ou editam registros existentes.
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
from ...database.models import CD, HardDrive
from ...repositories.catalog_repository import CatalogRepository
from ...services.music_service import ValidationError
from ...services.storage_service import CD_CONDITIONS, DRIVE_TYPES, StorageService

logger = logging.getLogger(__name__)


class CdDialog(QDialog):
    """Formulário de criação/edição de CD."""

    def __init__(self, window, cd_id: int | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._cd_id = cd_id
        self._service = StorageService()

        self.setWindowTitle("Editar CD" if cd_id else "Novo CD")
        self.setMinimumWidth(600)
        self.setModal(True)
        self._build_ui()
        if cd_id is not None:
            self._load(cd_id)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)

        self._identifier = QLineEdit()
        self._identifier.setPlaceholderText("Código/etiqueta do CD *")
        form.addRow("Identificador *", self._identifier)

        self._name = QLineEdit()
        self._name.setPlaceholderText("Nome ou título do disco")
        form.addRow("Nome", self._name)

        self._artist = QComboBox()
        self._artist.setEditable(True)
        self._artist.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._artist.lineEdit().setPlaceholderText("Artista (opcional)")
        form.addRow("Artista", self._artist)

        box = QHBoxLayout()
        self._year = QSpinBox()
        self._year.setRange(0, 3000)
        self._year.setSpecialValueText("—")
        self._year.setFixedWidth(120)
        self._tracks = QSpinBox()
        self._tracks.setRange(0, 999)
        self._tracks.setSpecialValueText("—")
        self._tracks.setFixedWidth(120)
        box.addWidget(self._year)
        box.addWidget(self._tracks)
        box.addStretch(1)
        form.addRow("Ano / Faixas", box)

        box2 = QHBoxLayout()
        self._condition = QComboBox()
        self._condition.addItem("—", None)
        for value, label in CD_CONDITIONS:
            self._condition.addItem(label, value)
        self._condition.setMinimumWidth(160)
        self._location = QLineEdit()
        self._location.setPlaceholderText("Local (ex.: sala, arquivo)")
        box2.addWidget(self._condition)
        box2.addWidget(self._location, 1)
        form.addRow("Estado / Local", box2)

        box3 = QHBoxLayout()
        self._shelf = QLineEdit()
        self._shelf.setPlaceholderText("Estante")
        self._drawer = QLineEdit()
        self._drawer.setPlaceholderText("Gaveta")
        self._box = QLineEdit()
        self._box.setPlaceholderText("Caixa")
        box3.addWidget(self._shelf)
        box3.addWidget(self._drawer)
        box3.addWidget(self._box)
        form.addRow("Estante/Gaveta/Caixa", box3)

        self._notes = QPlainTextEdit()
        self._notes.setPlaceholderText("Observações (opcional)")
        self._notes.setFixedHeight(80)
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

        with session_scope() as session:
            for option in CatalogRepository(session).artists():
                self._artist.addItem(option.label)

    def _load(self, cd_id: int) -> None:
        with session_scope() as session:
            cd = session.get(CD, cd_id)
            if cd is None:
                QMessageBox.warning(self, "CD", "Registro não encontrado.")
                self.reject()
                return
            self._identifier.setText(cd.identifier)
            self._name.setText(cd.name or "")
            self._artist.setCurrentText(cd.artist.name if cd.artist else "")
            self._year.setValue(cd.year or 0)
            self._tracks.setValue(cd.track_count or 0)
            index = self._condition.findData(cd.condition)
            if index >= 0:
                self._condition.setCurrentIndex(index)
            self._location.setText(cd.location or "")
            self._shelf.setText(cd.shelf or "")
            self._drawer.setText(cd.drawer or "")
            self._box.setText(cd.box or "")
            self._notes.setPlainText(cd.notes or "")

    def _save(self) -> None:
        data = {
            "identifier": self._identifier.text(),
            "name": self._name.text(),
            "artist_name": self._artist.currentText(),
            "year": self._year.value() or None,
            "track_count": self._tracks.value() or None,
            "condition": self._condition.currentData(),
            "location": self._location.text(),
            "shelf": self._shelf.text(),
            "drawer": self._drawer.text(),
            "box": self._box.text(),
            "notes": self._notes.toPlainText(),
        }
        try:
            if self._cd_id is not None:
                self._service.update_cd(self._cd_id, data)
                message = "CD atualizado"
            else:
                self._cd_id = self._service.create_cd(data)
                message = "CD cadastrado"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar CD")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()


class DriveDialog(QDialog):
    """Formulário de criação/edição de HD."""

    def __init__(self, window, drive_id: int | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._drive_id = drive_id
        self._service = StorageService()

        self.setWindowTitle("Editar HD" if drive_id else "Novo HD")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()
        if drive_id is not None:
            self._load(drive_id)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)

        self._identifier = QLineEdit()
        self._identifier.setPlaceholderText("Código/etiqueta do disco *")
        form.addRow("Identificador *", self._identifier)

        self._name = QLineEdit()
        self._name.setPlaceholderText("Nome de identificação *")
        form.addRow("Nome *", self._name)

        self._brand = QLineEdit()
        self._brand.setPlaceholderText("Marca (ex.: Seagate, WD)")
        form.addRow("Marca", self._brand)

        box = QHBoxLayout()
        self._capacity = QSpinBox()
        self._capacity.setRange(0, 100_000_000)
        self._capacity.setSpecialValueText("—")
        self._capacity.setSuffix(" GB")
        self._capacity.setFixedWidth(160)
        self._type = QComboBox()
        self._type.addItem("—", None)
        for value, label in DRIVE_TYPES:
            self._type.addItem(label, value)
        box.addWidget(self._capacity)
        box.addWidget(self._type, 1)
        form.addRow("Capacidade / Tipo", box)

        self._location = QLineEdit()
        self._location.setPlaceholderText("Local físico (ex.: estante B)")
        form.addRow("Local", self._location)

        self._description = QPlainTextEdit()
        self._description.setPlaceholderText("Descrição (opcional)")
        self._description.setFixedHeight(80)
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

    def _load(self, drive_id: int) -> None:
        with session_scope() as session:
            drive = session.get(HardDrive, drive_id)
            if drive is None:
                QMessageBox.warning(self, "HD", "Registro não encontrado.")
                self.reject()
                return
            self._identifier.setText(drive.identifier)
            self._name.setText(drive.name)
            self._brand.setText(drive.brand or "")
            self._capacity.setValue(drive.capacity_gb or 0)
            index = self._type.findData(drive.type)
            if index >= 0:
                self._type.setCurrentIndex(index)
            self._location.setText(drive.location or "")
            self._description.setPlainText(drive.description or "")
            self._notes.setPlainText(drive.notes or "")

    def _save(self) -> None:
        data = {
            "identifier": self._identifier.text(),
            "name": self._name.text(),
            "brand": self._brand.text(),
            "capacity_gb": self._capacity.value() or None,
            "type": self._type.currentData(),
            "location": self._location.text(),
            "description": self._description.toPlainText(),
            "notes": self._notes.toPlainText(),
        }
        try:
            if self._drive_id is not None:
                self._service.update_drive(self._drive_id, data)
                message = "HD atualizado"
            else:
                self._drive_id = self._service.create_drive(data)
                message = "HD cadastrado"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar HD")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()
