"""Janela principal: sidebar de navegação + pilha de páginas.

Responsabilidades:
- construir a sidebar (seções, botões de navegação, troca de tema);
- carregar páginas sob demanda (importação lazy — inicialização rápida);
- coordenar atualização das páginas quando os dados mudam
  (sinal ``data_changed``) e ao trocar de tema (``theme_changed``).
"""

from __future__ import annotations

import importlib
import logging

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import config
from . import icons, theme

logger = logging.getLogger(__name__)

# (id_da_página, rótulo, nome_do_ícone)
NAV_SECTIONS: list[tuple[str, list[tuple[str, str, str]]]] = [
    (
        "Coleção",
        [
            ("dashboard", "Dashboard", "dashboard"),
            ("library", "Biblioteca", "library"),
            ("artists", "Artistas", "artists"),
            ("albums", "Álbuns", "albums"),
            ("genres", "Gêneros", "genres"),
        ],
    ),
    (
        "Armazenamento",
        [
            ("cds", "CDs", "cd"),
            ("hard_drives", "HDs", "hdd"),
        ],
    ),
    (
        "Geral",
        [
            ("favorites", "Favoritos", "star"),
            ("reports", "Relatórios", "reports"),
            ("settings", "Configurações", "settings"),
        ],
    ),
]

# Importação lazy: cada página é carregada apenas quando visitada
PAGE_LOADERS: dict[str, tuple[str, str]] = {
    "dashboard": ("app.ui.dashboard.dashboard_page", "DashboardPage"),
    "library": ("app.ui.library.library_page", "LibraryPage"),
    "artists": ("app.ui.artists.artists_page", "ArtistsPage"),
    "albums": ("app.ui.albums.albums_page", "AlbumsPage"),
    "genres": ("app.ui.genres.genres_page", "GenresPage"),
    "cds": ("app.ui.cds.cds_page", "CdsPage"),
    "hard_drives": ("app.ui.hard_drives.hard_drives_page", "HardDrivesPage"),
    "favorites": ("app.ui.favorites.favorites_page", "FavoritesPage"),
    "reports": ("app.ui.reports.reports_page", "ReportsPage"),
    "settings": ("app.ui.settings.settings_page", "SettingsPage"),
}


class NavButton(QPushButton):
    """Botão de navegação da sidebar (ícone muda conforme o estado)."""

    def __init__(self, label: str, icon_name: str, page_id: str, parent: QWidget | None = None):
        super().__init__(label, parent)
        self.page_id = page_id
        self.icon_name = icon_name
        self.setObjectName("navButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)
        self.setIconSize(QSize(18, 18))
        self.setToolTip(f"Abrir {label}")
        self.toggled.connect(self._update_icon)
        self._update_icon(self.isChecked())

    def _update_icon(self, checked: bool) -> None:
        color = theme.color("accent_text") if checked else theme.color("text_muted")
        self.setIcon(icons.icon(self.icon_name, color, 18))

    def refresh_icon(self) -> None:
        self._update_icon(self.isChecked())


class Sidebar(QFrame):
    """Barra lateral com as seções do aplicativo."""

    navigation_requested = Signal(str)
    theme_toggle_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(232)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(4)

        # --- cabeçalho ---
        header = QHBoxLayout()
        header.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(
            icons.pixmap("music", theme.color("accent_text"), 26).scaled(
                26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        logo.setFixedSize(26, 26)
        header.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        app_title = QLabel(config.APP_NAME)
        app_title.setObjectName("appTitle")
        app_subtitle = QLabel("Coleção Musical")
        app_subtitle.setObjectName("appSubtitle")
        titles.addWidget(app_title)
        titles.addWidget(app_subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        layout.addLayout(header)

        layout.addSpacing(18)

        # --- navegação ---
        self._buttons: dict[str, NavButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        for section_label, items in NAV_SECTIONS:
            section = QLabel(section_label.upper())
            section.setObjectName("sidebarSection")
            layout.addWidget(section)
            for page_id, label, icon_name in items:
                button = NavButton(label, icon_name, page_id)
                layout.addWidget(button)
                self._buttons[page_id] = button
                self._group.addButton(button)
                button.clicked.connect(
                    lambda _checked=False, pid=page_id: self.navigation_requested.emit(pid)
                )
            layout.addSpacing(8)

        layout.addStretch(1)

        # --- rodapé: alternância de tema ---
        separator = QFrame()
        separator.setObjectName("sidebarSeparator")
        separator.setFixedHeight(1)
        layout.addWidget(separator)
        layout.addSpacing(8)

        self.theme_button = QPushButton()
        self.theme_button.setObjectName("ghost")
        self.theme_button.setFixedHeight(34)
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.clicked.connect(self.theme_toggle_requested.emit)
        layout.addWidget(self.theme_button)
        self.refresh_theme_button()

    def check_page(self, page_id: str) -> None:
        button = self._buttons.get(page_id)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def refresh_icons(self) -> None:
        """Recolore os ícones (após troca de tema)."""
        for button in self._buttons.values():
            button.refresh_icon()
        logo = self.findChildren(QLabel)[0]
        logo.setPixmap(
            icons.pixmap("music", theme.color("accent_text"), 26).scaled(
                26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.refresh_theme_button()

    def refresh_theme_button(self) -> None:
        dark = theme.current_theme() == "dark"
        icon_name = "sun" if dark else "moon"
        text = "Tema claro" if dark else "Tema escuro"
        self.theme_button.setIcon(
            icons.icon(icon_name, theme.color("text_muted"), 16)
        )
        self.theme_button.setText(text)
        self.theme_button.setToolTip(
            "Alternar entre tema escuro e tema claro"
        )


class MainWindow(QMainWindow):
    """Janela principal do Music Collection Manager."""

    data_changed = Signal(str)       # entidade alterada: "songs", "albums", ...
    theme_changed = Signal()         # tema trocou (repintar gráficos etc.)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} — v{config.APP_VERSION}")
        self.setMinimumSize(1080, 680)
        self.resize(1440, 900)

        self._pages: dict[str, QWidget] = {}
        self._current_page_id: str | None = None

        root = QWidget()
        root.setObjectName("rootWidget")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.sidebar = Sidebar()
        root_layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        root_layout.addWidget(self.stack, 1)

        self.setCentralWidget(root)

        self.sidebar.navigation_requested.connect(self.navigate)
        self.sidebar.theme_toggle_requested.connect(self.toggle_theme)

        # Atalho: Ctrl+F foca a busca da biblioteca
        shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        shortcut.activated.connect(self._focus_library_search)

        # Atalho: Ctrl+N cadastra uma música nova
        shortcut_new = QShortcut(QKeySequence("Ctrl+N"), self)
        shortcut_new.activated.connect(self._new_song_shortcut)

        # --- mensagem de status ---
        self.statusBar().showMessage("Pronto", 3000)

        self.navigate("dashboard")

    # ------------------------------------------------------------ navegação

    def navigate(self, page_id: str) -> None:
        """Navega para a página (carregando-a na primeira vez)."""
        try:
            page = self._get_page(page_id)
        except Exception:
            logger.exception("Falha ao carregar página %s", page_id)
            self.show_message(f"Erro ao abrir a página {page_id}", 5000)
            return

        self.stack.setCurrentWidget(page)
        self.sidebar.check_page(page_id)
        self._current_page_id = page_id
        self.statusBar().showMessage(
            self._page_title(page_id), 2000
        )
        self._call_page_method(page, "on_activated")

    def _get_page(self, page_id: str) -> QWidget:
        if page_id in self._pages:
            return self._pages[page_id]
        module_path, class_name = PAGE_LOADERS[page_id]
        module = importlib.import_module(module_path)
        page_class = getattr(module, class_name)
        page = page_class(self)   # páginas recebem a janela como referência
        self._pages[page_id] = page
        self.stack.addWidget(page)
        logger.info("Página %s carregada", page_id)
        return page

    @staticmethod
    def _page_title(page_id: str) -> str:
        for _section, items in NAV_SECTIONS:
            for pid, label, _icon in items:
                if pid == page_id:
                    return label
        return page_id

    @staticmethod
    def _call_page_method(page: QWidget, method_name: str) -> None:
        method = getattr(page, method_name, None)
        if callable(method):
            try:
                method()
            except Exception:
                logger.exception("Erro em %s.%s", type(page).__name__, method_name)

    def current_page_id(self) -> str | None:
        return self._current_page_id

    # ------------------------------------------------------------ atualização

    def notify_data_changed(self, entity: str = "all") -> None:
        """Avisa às páginas que os dados mudaram (atualização dinâmica)."""
        self.data_changed.emit(entity)
        if self._current_page_id:
            page = self._pages.get(self._current_page_id)
            if page is not None:
                self._call_page_method(page, "refresh")

    def refresh_current_page(self) -> None:
        if self._current_page_id:
            page = self._pages.get(self._current_page_id)
            if page is not None:
                self._call_page_method(page, "refresh")

    # ------------------------------------------------------------ tema

    def toggle_theme(self) -> None:
        new_theme = "light" if theme.current_theme() == "dark" else "dark"
        self.apply_theme(new_theme, persist=True)

    def apply_theme(self, theme_name: str, persist: bool = False) -> None:
        theme.apply_theme(QApplication.instance(), theme_name)
        self.sidebar.refresh_icons()
        self.theme_changed.emit()
        if persist:
            try:
                from ..services.settings_service import SettingsService

                SettingsService().set("theme", theme_name)
            except Exception:
                logger.exception("Não foi possível salvar o tema")
        self.show_message(
            "Tema claro aplicado" if theme_name == "light" else "Tema escuro aplicado"
        )

    # ------------------------------------------------------------ utilidades

    def show_message(self, text: str, timeout: int = 3000) -> None:
        self.statusBar().showMessage(text, timeout)

    def _focus_library_search(self) -> None:
        self.navigate("library")
        page = self._pages.get("library")
        if page is not None:
            method = getattr(page, "focus_search", None)
            if callable(method):
                method()

    def _new_song_shortcut(self) -> None:
        """Ctrl+N: abre o cadastro de música na página atual (ou na biblioteca)."""
        page = self._pages.get(self._current_page_id or "")
        method = getattr(page, "open_new_song_dialog", None) if page else None
        if not callable(method):
            self.navigate("library")
            page = self._pages.get("library")
            method = getattr(page, "open_new_song_dialog", None) if page else None
        if callable(method):
            method()

    # ------------------------------------------------------------ ciclo de vida

    def closeEvent(self, event) -> None:  # noqa: N802 (API Qt)
        try:
            from ..services.backup_service import BackupService

            BackupService().maybe_auto_backup()
        except Exception:
            logger.exception("Backup automático falhou ao encerrar")
        super().closeEvent(event)
