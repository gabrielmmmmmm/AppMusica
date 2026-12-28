"""Diálogo de importação de músicas (CSV/Excel) com preview.

Fluxo: arquivo → parse → validação por linha (dry-run) → o usuário vê o
preview (válidas e inválidas com o motivo) → só então é gravado.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...services.import_export_service import (
    ImportExportService,
    ImportPreview,
)
from ..storage.table_page import Column, _RowModel

logger = logging.getLogger(__name__)


class _PreviewRow:
    """Linha do preview (somente leitura)."""

    __slots__ = ("line", "title", "artist", "album", "status")

    def __init__(self, line: int, title: str, artist: str, album: str,
                 status: str):
        self.line = line
        self.title = title
        self.artist = artist
        self.album = album
        self.status = status


PREVIEW_COLUMNS = [
    Column("line", "Linha", Qt.AlignmentFlag.AlignCenter, 70),
    Column("title", "Título", width=300),
    Column("artist", "Artista", width=200),
    Column("album", "Álbum", width=200),
    Column("status", "Situação", width=320),
]


class ImportDialog(QDialog):
    """Preview da importação com autorização final do usuário."""

    def __init__(self, window, path: str | Path,
                 parent: QWidget | None = None):
        super().__init__(parent or window)
        self._window = window
        self._path = Path(path)
        self._service = ImportExportService()
        self._preview: ImportPreview = ImportPreview()

        self.setWindowTitle(f"Importar — {self._path.name}")
        self.setMinimumSize(860, 520)
        self.setModal(True)
        self._build_ui()
        self._load()

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel(f"Importar de {self._path.name}")
        title.setObjectName("pageTitle")
        subtitle = QLabel(
            "Revise as linhas antes de gravar. Linhas com erro não são "
            "importadas (o motivo aparece na coluna Situação)."
        )
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        self._summary = QLabel("Lendo o arquivo…")
        self._summary.setObjectName("pageSubtitle")
        root.addWidget(self._summary)

        table_card = QFrame()
        table_card.setObjectName("card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)

        self._table = QTableView()
        self._table.setObjectName("entityTable")
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionMode(QTableView.SelectionMode.NoSelection)
        self._table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(30)
        self._model = _RowModel(PREVIEW_COLUMNS, self._table)
        self._table.setModel(self._model)
        table_layout.addWidget(self._table)
        root.addWidget(table_card, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self._import_button = buttons.button(
            QDialogButtonBox.StandardButton.Save
        )
        self._import_button.setText("Importar")
        self._import_button.setObjectName("primary")
        self._import_button.setEnabled(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            "Cancelar"
        )
        buttons.accepted.connect(self._run_import)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ------------------------------------------------------------ carga

    def _load(self) -> None:
        try:
            rows = self._service.parse_file(self._path)
            self._preview = self._service.validate_rows(rows)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao ler %s", self._path)
            QMessageBox.critical(
                self, "Erro",
                f"Não foi possível ler o arquivo:\n{self._path}",
            )
            self.reject()
            return

        if not self._preview.rows:
            QMessageBox.information(
                self, "Importar",
                "Nenhuma linha de dados encontrada no arquivo "
                "(verifique se há cabeçalho e ao menos uma música).",
            )
            self.reject()
            return

        display = []
        for row in self._preview.rows:
            display.append(_PreviewRow(
                line=row.line,
                title=str(row.data.get("title") or "—"),
                artist=str(row.data.get("artist_name") or "—"),
                album=str(row.data.get("album_title") or "—"),
                status=row.error or "Pronta para importar",
            ))
        self._model.set_rows(display)

        total = len(self._preview.rows)
        valid = len(self._preview.valid)
        invalid = len(self._preview.invalid)
        self._summary.setText(
            f"{total} linha(s) encontrada(s) — "
            f"{valid} pronta(s) para importar, {invalid} com erro."
        )
        self._import_button.setText(f"Importar {valid} música(s)")
        self._import_button.setEnabled(valid > 0)

    # ------------------------------------------------------------ ação

    def _run_import(self) -> None:
        valid = self._preview.valid
        if not valid:
            return
        answer = QMessageBox.question(
            self,
            "Confirmar importação",
            f"Importar {len(valid)} música(s) para a biblioteca?\n\n"
            "Artistas, álbuns e gêneros ausentes serão criados "
            "automaticamente.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            result = self._service.import_rows(valid)
        except Exception:  # noqa: BLE001
            logger.exception("Falha na importação")
            QMessageBox.critical(self, "Erro",
                                 "Falha ao importar o arquivo.")
            return

        imported = result["imported"]
        failed = result["failed"]
        message = f"{imported} música(s) importada(s) com sucesso."
        if failed:
            details = "\n".join(
                f"Linha {line}: {reason}" for line, reason in failed[:8]
            )
            if len(failed) > 8:
                details += f"\n… e mais {len(failed) - 8} erro(s)."
            message += f"\n\n{len(failed)} linha(s) não importada(s):\n{details}"
            QMessageBox.warning(self, "Importação parcial", message)
        else:
            self._window.show_message(message)
        self._window.notify_data_changed("library")
        self.accept()
