"""Página de Configurações.

- aparência (tema escuro/claro aplicado e persistido na hora);
- biblioteca (tamanho de página e visão padrão);
- enriquecimento online (chaves usadas pela Etapa 9);
- backups manual/automático com lista e restauração (Etapa 11);
- caminhos de dados com atalho para abrir as pastas;
- restauração dos valores padrão (com confirmação).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core import config as app_config
from ...core.paths import (
    backups_dir,
    cache_dir,
    covers_dir,
    data_dir,
    db_path,
    logs_dir,
)
from ...database.connection import session_scope
from ...database.models import Setting
from ...services.backup_service import BackupService
from ...services.settings_service import SettingsService
from .. import icons, theme
from ..storage.table_page import Column, _RowModel

logger = logging.getLogger(__name__)

PAGE_SIZE_CHOICES = [str(size) for size in app_config.PAGE_SIZE_CHOICES]
VIEW_CHOICES = [
    ("table", "Tabela"),
    ("list", "Lista"),
    ("cards", "Cartões"),
]
COVER_QUALITY = [
    ("high", "Alta"),
    ("medium", "Média"),
    ("low", "Baixa"),
]
BACKUP_INTERVAL_CHOICES = [
    ("1", "Diário"),
    ("3", "A cada 3 dias"),
    ("7", "Semanal"),
    ("14", "Quinzenal"),
    ("30", "Mensal"),
]
BACKUP_COLUMNS = [
    Column("name", "Arquivo", width=330),
    Column("date", "Data", Qt.AlignmentFlag.AlignCenter, 170),
    Column("size", "Tamanho", Qt.AlignmentFlag.AlignRight, 100),
]


class _BackupRow:
    """Linha da tabela de backups (o modelo lê só as colunas)."""

    __slots__ = ("name", "date", "size", "path")

    def __init__(self, name: str, date: str, size: str, path) -> None:
        self.name = name
        self.date = date
        self.size = size
        self.path = path


def _card(title: str, description: str = "") -> tuple[QFrame, QVBoxLayout]:
    """Cria um cartão com título (e descrição opcional)."""
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(10)

    heading = QLabel(title)
    heading.setObjectName("sectionTitle")
    layout.addWidget(heading)
    if description:
        note = QLabel(description)
        note.setObjectName("pageSubtitle")
        note.setWordWrap(True)
        layout.addWidget(note)
    return frame, layout


class SettingsPage(QWidget):
    """Configurações do aplicativo."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._service = SettingsService()
        self._build_ui()
        self._load_values()
        window.theme_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Configurações")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Preferências do aplicativo (salvas automaticamente)")
        subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        from app import __version__

        version = QLabel(f"Versão {__version__}")
        version.setObjectName("pageSubtitle")
        header.addWidget(version)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        columns = QVBoxLayout(body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(14)

        # --- aparência ---
        appearance, layout = _card(
            "Aparência",
            "Tema visual do aplicativo (aplicado imediatamente).",
        )
        row = QHBoxLayout()
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("Tema escuro", "dark")
        self._theme_combo.addItem("Tema claro", "light")
        self._theme_combo.setMinimumWidth(220)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_changed_by_ui)
        row.addWidget(QLabel("Tema:"))
        row.addWidget(self._theme_combo)
        row.addStretch(1)
        layout.addLayout(row)
        columns.addWidget(appearance)

        # --- biblioteca ---
        library, layout = _card(
            "Biblioteca",
            "Como as músicas são exibidas e paginadas.",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("Itens por página:"), 0, 0)
        self._page_size_combo = QComboBox()
        self._page_size_combo.addItems(PAGE_SIZE_CHOICES)
        self._page_size_combo.setMinimumWidth(120)
        self._page_size_combo.currentTextChanged.connect(self._on_page_size_changed)
        grid.addWidget(self._page_size_combo, 0, 1)

        grid.addWidget(QLabel("Visão padrão:"), 1, 0)
        self._view_combo = QComboBox()
        for key, label in VIEW_CHOICES:
            self._view_combo.addItem(label, key)
        self._view_combo.setMinimumWidth(160)
        self._view_combo.currentIndexChanged.connect(self._on_view_changed)
        grid.addWidget(self._view_combo, 1, 1)

        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)
        columns.addWidget(library)

        # --- enriquecimento online ---
        enrich, layout = _card(
            "Enriquecimento online",
            "Consultas a MusicBrainz/Cover Art/Wikipedia para completar "
            "dados de álbuns e artistas. Dados manuais nunca são "
            "sobrescritos sem autorização.",
        )
        self._auto_enrich = QCheckBox(
            "Consultar automaticamente ao cadastrar álbum/artista"
        )
        self._musicbrainz = QCheckBox("Usar MusicBrainz (identificadores)")
        self._wikipedia = QCheckBox("Usar Wikipedia (biografias/descrições)")
        self._overwrite = QCheckBox(
            "Permitir sobrescrever dados já preenchidos manualmente"
        )
        self._overwrite.setStyleSheet("color: %s;" % theme.color("amber"))
        for checkbox in (self._auto_enrich, self._musicbrainz,
                         self._wikipedia, self._overwrite):
            layout.addWidget(checkbox)
            checkbox.toggled.connect(self._on_enrich_toggled)

        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("Qualidade das capas:"))
        self._cover_quality = QComboBox()
        for key, label in COVER_QUALITY:
            self._cover_quality.addItem(label, key)
        self._cover_quality.setMinimumWidth(140)
        self._cover_quality.currentIndexChanged.connect(
            self._on_cover_quality_changed
        )
        quality_row.addWidget(self._cover_quality)
        quality_row.addStretch(1)
        layout.addLayout(quality_row)
        columns.addWidget(enrich)

        # --- dados ---
        data_card, layout = _card(
            "Dados do aplicativo",
            "Localização dos arquivos usados pelo Music Collection Manager.",
        )
        paths = [
            ("Banco de dados", db_path()),
            ("Capas e fotos", covers_dir()),
            ("Backups", backups_dir()),
            ("Cache", cache_dir()),
            ("Logs", logs_dir()),
            ("Pasta de dados", data_dir()),
        ]
        for label, path in paths:
            row = QHBoxLayout()
            name = QLabel(label)
            name.setFixedWidth(140)
            value = QLabel(str(path))
            value.setObjectName("pageSubtitle")
            value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            open_button = QPushButton("Abrir")
            open_button.setIcon(
                icons.icon("folder", theme.color("text_muted"), 14)
            )
            open_button.setCursor(Qt.CursorShape.PointingHandCursor)
            open_button.clicked.connect(
                lambda _checked=False, p=path: self._open_path(p)
            )
            row.addWidget(name)
            row.addWidget(value, 1)
            row.addWidget(open_button)
            layout.addLayout(row)
        columns.addWidget(data_card)

        # --- backups (Etapa 11) ---
        backup_card, layout = _card(
            "Backups",
            "Cópia de segurança do banco de dados em data/backups. "
            "A restauração substitui os dados atuais (um backup de "
            "segurança é criado antes).",
        )
        self._auto_backup = QCheckBox("Backup automático na saída do app")
        self._auto_backup.toggled.connect(self._on_auto_backup_toggled)
        layout.addWidget(self._auto_backup)

        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Intervalo:"))
        self._backup_interval = QComboBox()
        for value, label in BACKUP_INTERVAL_CHOICES:
            self._backup_interval.addItem(label, value)
        self._backup_interval.setMinimumWidth(160)
        self._backup_interval.currentIndexChanged.connect(
            self._on_backup_interval_changed
        )
        interval_row.addWidget(self._backup_interval)
        interval_row.addStretch(1)
        layout.addLayout(interval_row)

        self._backup_table = QTableView()
        self._backup_table.setObjectName("entityTable")
        self._backup_table.setAlternatingRowColors(True)
        self._backup_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._backup_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._backup_table.verticalHeader().setVisible(False)
        self._backup_table.verticalHeader().setDefaultSectionSize(30)
        self._backup_model = _RowModel(BACKUP_COLUMNS, self._backup_table)
        self._backup_table.setModel(self._backup_model)
        backup_header = self._backup_table.horizontalHeader()
        backup_header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        backup_header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        backup_header.setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self._backup_table.setMinimumHeight(140)
        layout.addWidget(self._backup_table)

        backup_buttons = QHBoxLayout()
        backup_buttons.setSpacing(8)
        self._backup_now = QPushButton("Criar backup agora")
        self._backup_now.setIcon(
            icons.icon("save", theme.color("text_muted"), 15)
        )
        self._backup_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self._backup_now.clicked.connect(self._create_backup)
        backup_buttons.addWidget(self._backup_now)

        self._restore_button = QPushButton("Restaurar selecionado")
        self._restore_button.setIcon(
            icons.icon("refresh", theme.color("amber"), 15)
        )
        self._restore_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restore_button.clicked.connect(self._restore_selected)
        backup_buttons.addWidget(self._restore_button)

        open_backups = QPushButton("Abrir pasta")
        open_backups.setIcon(
            icons.icon("folder", theme.color("text_muted"), 14)
        )
        open_backups.setCursor(Qt.CursorShape.PointingHandCursor)
        open_backups.clicked.connect(
            lambda _checked=False: self._open_path(backups_dir())
        )
        backup_buttons.addWidget(open_backups)
        backup_buttons.addStretch(1)
        layout.addLayout(backup_buttons)

        self._backup_status = QLabel("")
        self._backup_status.setObjectName("pageSubtitle")
        layout.addWidget(self._backup_status)
        columns.addWidget(backup_card)

        # --- restaurar ---
        reset_card, layout = _card(
            "Restaurar padrões",
            "Remove todas as personalizações salvas (tema, paginação, "
            "enriquecimento). Nenhum dado da coleção é afetado.",
        )
        reset_row = QHBoxLayout()
        self._reset_button = QPushButton("Restaurar configurações padrão")
        self._reset_button.setIcon(
            icons.icon("refresh", theme.color("text_muted"), 15)
        )
        self._reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_button.clicked.connect(self._reset_settings)
        reset_row.addWidget(self._reset_button)
        reset_row.addStretch(1)
        layout.addLayout(reset_row)
        columns.addWidget(reset_card)

        columns.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

    # ------------------------------------------------------------ carga

    def _load_values(self) -> None:
        settings = self._service

        theme_name = str(settings.get("theme", "dark"))
        index = self._theme_combo.findData(theme_name)
        if index >= 0:
            self._theme_combo.blockSignals(True)
            self._theme_combo.setCurrentIndex(index)
            self._theme_combo.blockSignals(False)

        page_size = str(settings.get("page_size", app_config.PAGE_SIZE_DEFAULT))
        if page_size in PAGE_SIZE_CHOICES:
            self._page_size_combo.blockSignals(True)
            self._page_size_combo.setCurrentText(page_size)
            self._page_size_combo.blockSignals(False)

        view = str(settings.get("library_view", "table"))
        index = self._view_combo.findData(view)
        if index >= 0:
            self._view_combo.blockSignals(True)
            self._view_combo.setCurrentIndex(index)
            self._view_combo.blockSignals(False)

        self._auto_enrich.blockSignals(True)
        self._musicbrainz.blockSignals(True)
        self._wikipedia.blockSignals(True)
        self._overwrite.blockSignals(True)
        self._auto_enrich.setChecked(bool(settings.get("auto_enrich", True)))
        self._musicbrainz.setChecked(
            bool(settings.get("musicbrainz_enabled", True))
        )
        self._wikipedia.setChecked(bool(settings.get("wikipedia_enabled", True)))
        self._overwrite.setChecked(
            bool(settings.get("enrich_overwrite_manual", False))
        )
        self._auto_enrich.blockSignals(False)
        self._musicbrainz.blockSignals(False)
        self._wikipedia.blockSignals(False)
        self._overwrite.blockSignals(False)

        quality = str(settings.get("cover_quality", "high"))
        index = self._cover_quality.findData(quality)
        if index >= 0:
            self._cover_quality.blockSignals(True)
            self._cover_quality.setCurrentIndex(index)
            self._cover_quality.blockSignals(False)

        self._auto_backup.blockSignals(True)
        self._auto_backup.setChecked(
            bool(settings.get("auto_backup_enabled", False))
        )
        self._auto_backup.blockSignals(False)

        interval = str(settings.get("auto_backup_interval_days", 7))
        index = self._backup_interval.findData(interval)
        if index >= 0:
            self._backup_interval.blockSignals(True)
            self._backup_interval.setCurrentIndex(index)
            self._backup_interval.blockSignals(False)

        self._load_backups()

    # ------------------------------------------------------------ handlers

    def _on_theme_changed_by_ui(self, index: int) -> None:
        name = self._theme_combo.itemData(index)
        if not name or name == theme.current_theme():
            return
        self._window.apply_theme(str(name), persist=True)

    def _on_page_size_changed(self, text: str) -> None:
        try:
            size = int(text)
        except ValueError:
            return
        self._service.set("page_size", size)
        library = self._window._pages.get("library")
        if library is not None and hasattr(library, "set_page_size"):
            library.set_page_size(size)
        self._window.show_message(f"{size} itens por página")

    def _on_view_changed(self, index: int) -> None:
        view = self._view_combo.itemData(index)
        if not view:
            return
        self._service.set("library_view", str(view))
        library = self._window._pages.get("library")
        if library is not None and hasattr(library, "set_view_mode"):
            library.set_view_mode(str(view))
        self._window.show_message("Visão padrão da biblioteca atualizada")

    def _on_enrich_toggled(self, _checked: bool) -> None:
        self._service.update(
            {
                "auto_enrich": self._auto_enrich.isChecked(),
                "musicbrainz_enabled": self._musicbrainz.isChecked(),
                "wikipedia_enabled": self._wikipedia.isChecked(),
                "enrich_overwrite_manual": self._overwrite.isChecked(),
            }
        )
        self._window.show_message("Preferências de enriquecimento salvas")

    def _on_cover_quality_changed(self, index: int) -> None:
        quality = self._cover_quality.itemData(index)
        if not quality:
            return
        self._service.set("cover_quality", str(quality))
        self._window.show_message("Qualidade das capas atualizada")

    def _open_path(self, path) -> None:
        url = QUrl.fromLocalFile(str(path))
        if not QDesktopServices.openUrl(url):
            self._window.show_message("Não foi possível abrir a pasta", 4000)

    # ------------------------------------------------------------ backups

    def _load_backups(self) -> None:
        """Lista os backups disponíveis na tabela."""
        service = BackupService()
        entries = service.list_backups()
        rows = []
        for entry in entries:
            rows.append(_BackupRow(
                name=entry.path.name,
                date=entry.modified_at.astimezone().strftime(
                    "%d/%m/%Y %H:%M"
                ),
                size=service.format_size(entry.size),
                path=entry.path,
            ))
        self._backup_model.set_rows(rows)
        self._restore_button.setEnabled(bool(rows))
        if entries:
            self._backup_status.setText(
                f"{len(entries)} backup(s) em {backups_dir()}"
            )
        else:
            self._backup_status.setText(
                f"Nenhum backup ainda — a pasta é {backups_dir()}"
            )

    def _create_backup(self) -> None:
        try:
            target = BackupService().backup_now(reason="manual")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao criar backup")
            QMessageBox.critical(
                self, "Erro", "Não foi possível criar o backup."
            )
            return
        self._load_backups()
        self._window.show_message(f"Backup criado: {target.name}")

    def _restore_selected(self) -> None:
        index = self._backup_table.currentIndex()
        if not index.isValid():
            QMessageBox.information(
                self, "Restaurar",
                "Selecione um backup na lista primeiro.",
            )
            return
        row = self._backup_model.rows[index.row()]
        answer = QMessageBox.warning(
            self,
            "Restaurar backup",
            f"Restaurar o banco de dados a partir de:\n{row.name}\n\n"
            "Seus dados atuais serão SUBSTITUÍDOS. Um backup de segurança "
            "do estado atual é criado automaticamente antes.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            BackupService().restore(row.path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao restaurar %s", row.path)
            QMessageBox.critical(
                self, "Erro", f"Falha ao restaurar o backup:\n{exc}"
            )
            return
        self._load_backups()
        self._window.show_message("Banco de dados restaurado com sucesso")
        self._window.notify_data_changed("all")

    def _on_auto_backup_toggled(self, checked: bool) -> None:
        self._service.set("auto_backup_enabled", bool(checked))
        if checked:
            self._window.show_message("Backup automático ativado")
        else:
            self._window.show_message("Backup automático desativado")

    def _on_backup_interval_changed(self, index: int) -> None:
        days = self._backup_interval.itemData(index)
        if not days:
            return
        self._service.set("auto_backup_interval_days", int(days))
        self._window.show_message("Intervalo de backup automático atualizado")

    def _reset_settings(self) -> None:
        answer = QMessageBox.warning(
            self,
            "Restaurar padrões",
            "Restaurar todas as configurações para os valores padrão?\n\n"
            "Nada da coleção (músicas, álbuns, capas) será afetado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with session_scope() as session:
                for row in session.query(Setting).all():
                    session.delete(row)
            self._service.invalidate_cache()
            self._load_values()
            self._window.apply_theme(
                str(self._service.get("theme", "dark")), persist=False
            )
            library = self._window._pages.get("library")
            if library is not None and hasattr(library, "set_page_size"):
                library.set_page_size(
                    int(self._service.get("page_size",
                                          app_config.PAGE_SIZE_DEFAULT))
                )
            self._window.show_message("Configurações restauradas")
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao restaurar configurações")
            self._window.show_message(
                "Erro ao restaurar as configurações", 4000
            )

    def _on_theme_changed(self) -> None:
        """Recolora os ícones após troca de tema (vinda da janela)."""
        muted = theme.color("text_muted")
        self._reset_button.setIcon(icons.icon("refresh", muted, 15))
        self._overwrite.setStyleSheet(f"color: {theme.color('amber')};")
        self._backup_now.setIcon(icons.icon("save", muted, 15))
        self._restore_button.setIcon(
            icons.icon("refresh", theme.color("amber"), 15)
        )
        for button in self.findChildren(QPushButton):
            if button is self._reset_button:
                continue
            if button.text().startswith("Abrir"):
                button.setIcon(icons.icon("folder", muted, 14))
        self._theme_combo.blockSignals(True)
        index = self._theme_combo.findData(theme.current_theme())
        if index >= 0:
            self._theme_combo.setCurrentIndex(index)
        self._theme_combo.blockSignals(False)

    # ------------------------------------------------------------ API

    def refresh(self) -> None:
        self._load_values()

    def on_activated(self) -> None:
        self._load_values()

    def focus_search(self) -> None:
        """Sem caixa de busca nesta página."""
        return None
