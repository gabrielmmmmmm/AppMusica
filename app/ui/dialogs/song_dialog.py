"""Diálogo de cadastro/edição de música.

- formulário completo (dados manuais + mídia + localização);
- autocompletar de artista/álbum/gênero (cria registros novos ao salvar);
- leitura opcional de metadados do arquivo via Mutagen — preenche apenas
  os campos VAZIOS (nunca sobrescreve dados já digitados);
- validação amigável antes de gravar (via ``MusicService``).
"""

from __future__ import annotations

import logging
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...database.connection import session_scope
from ...database.models import Song
from ...repositories.catalog_repository import CatalogRepository
from ...services.music_service import MusicService, ValidationError
from ...utils.formatters import format_duration, parse_duration, parse_int
from .. import icons, theme

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = (
    "Áudios (*.mp3 *.flac *.wav *.ogg *.m4a *.aac *.wma *.opus *.alac);;"
    "Todos os arquivos (*.*)"
)

FORMATS = ("MP3", "FLAC", "WAV", "OGG", "M4A", "AAC", "WMA", "OPUS", "ALAC")
BITRATES = ("128", "192", "256", "320", "1411")


def _editable_combo(placeholder: str) -> QComboBox:
    """ComboBox editável com autocomplete case-insensitive."""
    combo = QComboBox()
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.lineEdit().setPlaceholderText(placeholder)
    combo.lineEdit().setClearButtonEnabled(True)
    from PySide6.QtCore import QStringListModel
    from PySide6.QtWidgets import QCompleter

    completer = QCompleter([], combo)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    combo.setCompleter(completer)
    return combo


class SongDialog(QDialog):
    """Formulário de criação/edição de uma música."""

    def __init__(self, window, song_id: int | None = None, parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._song_id = song_id
        self._service = MusicService()

        self.setWindowTitle("Editar música" if song_id else "Nova música")
        self.setMinimumWidth(640)
        self.setModal(True)
        self._build_ui()
        self._load_catalog()
        if song_id is not None:
            self._load_song(song_id)

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)

        # --- identificação ---
        self._title = QLineEdit()
        self._title.setPlaceholderText("Título da música *")
        form.addRow("Título *", self._title)

        self._artist = _editable_combo("Artista *")
        form.addRow("Artista *", self._artist)

        self._album = _editable_combo("Álbum (opcional)")
        form.addRow("Álbum", self._album)

        self._genre = _editable_combo("Gênero (opcional)")
        form.addRow("Gênero", self._genre)

        # --- numeração ---
        row = QHBoxLayout()
        self._track = self._spin(0, 9999, "—")
        self._year = self._spin(0, 3000, "—")
        self._year.setSuffix("  ")
        row.addWidget(self._track)
        row.addWidget(self._year)
        row.addStretch(1)
        form.addRow("Faixa / Ano", row)

        # --- áudio ---
        row = QHBoxLayout()
        self._duration = QLineEdit()
        self._duration.setPlaceholderText("3:45")
        self._duration.setMaximumWidth(110)
        self._format = QComboBox()
        self._format.setEditable(True)
        self._format.addItems(FORMATS)
        self._format.setMaximumWidth(110)
        self._bitrate = QComboBox()
        self._bitrate.setEditable(True)
        self._bitrate.addItems(BITRATES)
        self._bitrate.setMaximumWidth(110)
        row.addWidget(self._duration)
        row.addWidget(self._format)
        row.addWidget(self._bitrate)
        row.addStretch(1)
        form.addRow("Duração / Formato / Bitrate", row)

        # --- mídia ---
        self._media_type = QComboBox()
        self._media_type.addItem("HD / digital", "DIGITAL")
        self._media_type.addItem("CD / física", "PHYSICAL")
        form.addRow("Tipo de mídia", self._media_type)

        self._cd = QComboBox()
        self._cd.addItem("(nenhum)", None)
        form.addRow("CD de origem", self._cd)

        self._hard_drive = QComboBox()
        self._hard_drive.addItem("(nenhum)", None)
        form.addRow("HD de origem", self._hard_drive)

        # --- arquivo / localização ---
        file_row = QHBoxLayout()
        self._file_path = QLineEdit()
        self._file_path.setPlaceholderText("Caminho do arquivo de áudio")
        browse = QPushButton("…")
        browse.setObjectName("iconButton")
        browse.setFixedWidth(40)
        browse.setToolTip("Escolher arquivo de áudio")
        browse.clicked.connect(self._browse_file)
        file_row.addWidget(self._file_path, 1)
        file_row.addWidget(browse)
        form.addRow("Arquivo", file_row)

        meta_button = QPushButton("Ler metadados do arquivo")
        meta_button.setIcon(icons.icon("download", theme.color("text_muted"), 15))
        meta_button.setToolTip(
            "Preenche os campos vazios com as tags do arquivo selecionado"
        )
        meta_button.clicked.connect(self._read_metadata)
        form.addRow("", meta_button)

        self._physical = QLineEdit()
        self._physical.setPlaceholderText(
            "Ex.: Estante A, caixa 3 (para músicas de CD)"
        )
        form.addRow("Localização física", self._physical)

        self._composer = QLineEdit()
        self._composer.setPlaceholderText("Compositor (opcional)")
        form.addRow("Compositor", self._composer)

        self._notes = QPlainTextEdit()
        self._notes.setPlaceholderText("Observações (opcional)")
        self._notes.setFixedHeight(70)
        form.addRow("Observações", self._notes)

        root.addLayout(form)

        # --- botões ---
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    @staticmethod
    def _spin(minimum: int, maximum: int, special: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setSpecialValueText(special)
        spin.setValue(0)
        spin.setFixedWidth(110)
        return spin

    # ------------------------------------------------------------ catálogo

    def _load_catalog(self) -> None:
        with session_scope() as session:
            catalog = CatalogRepository(session)
            artists = [o.label for o in catalog.artists()]
            albums = [o.label for o in catalog.albums()]
            genres = [o.label for o in catalog.genres()]
            cds = catalog.cds()
            drives = catalog.hard_drives()

        for combo, items in (
            (self._artist, artists), (self._album, albums), (self._genre, genres)
        ):
            combo.addItems(items)
            model = combo.completer().model()
            if hasattr(model, "setStringList"):
                model.setStringList(items)
            else:
                from PySide6.QtCore import QStringListModel

                combo.completer().setModel(QStringListModel(items, combo))

        for option in cds:
            self._cd.addItem(option.label, option.id)
        for option in drives:
            self._hard_drive.addItem(option.label, option.id)

    # ------------------------------------------------------------ edição

    def _load_song(self, song_id: int) -> None:
        song = self._service.get_song(song_id)
        if song is None:
            QMessageBox.warning(self, "Música", "Registro não encontrado.")
            self.reject()
            return
        self._title.setText(song.title)
        self._artist.setCurrentText(song.artist.name if song.artist else "")
        self._album.setCurrentText(song.album.title if song.album else "")
        self._genre.setCurrentText(song.genre.name if song.genre else "")
        self._track.setValue(song.track_number or 0)
        self._year.setValue(song.year or 0)
        self._duration.setText(format_duration(song.duration_seconds)
                               if song.duration_seconds else "")
        if song.format:
            self._format.setCurrentText(song.format)
        if song.bitrate:
            self._bitrate.setCurrentText(str(song.bitrate))
        media = str(getattr(song.media_type, "value", song.media_type))
        index = self._media_type.findData(media)
        if index >= 0:
            self._media_type.setCurrentIndex(index)
        self._select(self._cd, song.cd_id)
        self._select(self._hard_drive, song.hard_drive_id)
        self._file_path.setText(song.file_path or "")
        self._physical.setText(song.physical_location or "")
        self._composer.setText(song.composer or "")
        self._notes.setPlainText(song.notes or "")

    @staticmethod
    def _select(combo: QComboBox, data) -> None:  # noqa: ANN001
        index = combo.findData(data)
        if index >= 0:
            combo.setCurrentIndex(index)

    # ------------------------------------------------------------ arquivo

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Escolher arquivo de áudio",
            self._file_path.text() or os.path.expanduser("~"),
            AUDIO_EXTENSIONS,
        )
        if path:
            self._file_path.setText(path)

    def _read_metadata(self) -> None:
        """Preenche apenas os campos vazios com as tags do arquivo (Mutagen)."""
        path = self._file_path.text().strip()
        if not path:
            QMessageBox.information(
                self, "Metadados",
                "Escolha primeiro um arquivo de áudio (campo Arquivo).",
            )
            return
        if not os.path.isfile(path):
            QMessageBox.warning(self, "Metadados", f"Arquivo não encontrado:\n{path}")
            return
        try:
            tags = self._read_tags(path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao ler metadados")
            QMessageBox.warning(
                self, "Metadados", f"Não foi possível ler as tags:\n{exc}"
            )
            return

        filled: list[str] = []

        def fill(field: QLineEdit, value: str | None, label: str) -> None:
            if value and not field.text().strip():
                field.setText(value)
                filled.append(label)

        def fill_combo(combo: QComboBox, value: str | None, label: str) -> None:
            if value and not combo.currentText().strip():
                combo.setCurrentText(value)
                filled.append(label)

        fill(self._title, tags.get("title"), "título")
        fill_combo(self._artist, tags.get("artist"), "artista")
        fill_combo(self._album, tags.get("album"), "álbum")
        fill_combo(self._genre, tags.get("genre"), "gênero")
        fill(self._composer, tags.get("composer"), "compositor")
        if tags.get("year") and self._year.value() == 0:
            self._year.setValue(tags["year"])
            filled.append("ano")
        if tags.get("track") and self._track.value() == 0:
            self._track.setValue(tags["track"])
            filled.append("faixa")
        if tags.get("duration") and not self._duration.text().strip():
            self._duration.setText(format_duration(tags["duration"]))
            filled.append("duração")
        if tags.get("format") and self._format.currentText() != tags["format"]:
            self._format.setCurrentText(tags["format"])
            filled.append("formato")
        if tags.get("bitrate") and not self._bitrate.currentText().strip():
            self._bitrate.setCurrentText(str(tags["bitrate"]))
            filled.append("bitrate")

        if filled:
            self._window.show_message(
                f"Metadados lidos: {', '.join(filled)} preenchidos"
            )
        else:
            self._window.show_message(
                "Metadados lidos — todos os campos já estavam preenchidos"
            )

    @staticmethod
    def _read_tags(path: str) -> dict:
        """Lê tags do arquivo com Mutagen (somente leitura)."""
        from mutagen import File as MutagenFile

        audio = MutagenFile(path, easy=True)
        if audio is None:
            raise ValueError("Formato de áudio não reconhecido")

        def first(key: str) -> str | None:
            value = audio.tags.get(key) if audio.tags else None
            if isinstance(value, (list, tuple)):
                value = value[0] if value else None
            return str(value).strip() if value else None

        info = getattr(audio, "info", None)
        year = None
        date = first("date") or first("year")
        if date:
            digits = "".join(ch for ch in date[:4] if ch.isdigit())
            year = int(digits) if len(digits) == 4 else None

        track = None
        track_text = first("tracknumber")
        if track_text:
            track = parse_int(track_text.split("/")[0])

        duration = int(info.length) if info and getattr(info, "length", None) else None
        bitrate = None
        if info and getattr(info, "bitrate", None):
            bitrate = max(1, int(info.bitrate // 1000))

        return {
            "title": first("title"),
            "artist": first("artist"),
            "album": first("album"),
            "genre": first("genre"),
            "composer": first("composer"),
            "year": year,
            "track": track,
            "duration": duration,
            "format": os.path.splitext(path)[1].lstrip(".").upper() or None,
            "bitrate": bitrate,
        }

    # ------------------------------------------------------------ salvar

    def _collect(self) -> dict:
        return {
            "title": self._title.text(),
            "artist_name": self._artist.currentText(),
            "album_title": self._album.currentText(),
            "genre_name": self._genre.currentText(),
            "year": self._year.value() or None,
            "track_number": self._track.value() or None,
            "composer": self._composer.text(),
            "duration_seconds": parse_duration(self._duration.text()),
            "format": self._format.currentText(),
            "bitrate": parse_int(self._bitrate.currentText()),
            "media_type": self._media_type.currentData(),
            "file_path": self._file_path.text(),
            "physical_location": self._physical.text(),
            "notes": self._notes.toPlainText(),
            "cd_id": self._cd.currentData(),
            "hard_drive_id": self._hard_drive.currentData(),
        }

    def _save(self) -> None:
        try:
            data = self._collect()
            if self._song_id is not None:
                self._service.update_song(self._song_id, data)
                message = "Música atualizada"
            else:
                self._service.create_song(data)
                message = "Música cadastrada"
        except ValidationError as exc:
            QMessageBox.warning(self, "Dados inválidos", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao salvar música")
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{exc}")
            return
        self._window.show_message(message)
        self.accept()

    def song_id(self) -> int | None:
        return self._song_id
