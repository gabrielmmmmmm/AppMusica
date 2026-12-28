"""Biblioteca musical: 3 visões (tabela, lista compacta, cards), paginação,
ordenação por coluna, busca instantânea e seleção múltipla."""

from __future__ import annotations

import logging

from PySide6.QtCore import QModelIndex, QSize, Qt, QStringListModel, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core import config
from ...database.connection import session_scope
from ...repositories.catalog_repository import CatalogRepository
from ...repositories.song_repository import SongFilters, SongRepository
from .. import icons, theme
from ..components.pagination import PaginationBar
from .filter_bar import FilterBar
from .song_models import (
    COLUMNS,
    COLUMN_KEYS,
    SongItemDelegate,
    SongTableModel,
    SongVisualModel,
)

logger = logging.getLogger(__name__)

VIEW_MODES = ("table", "list", "cards")


class LibraryPage(QWidget):
    """Página central de visualização das músicas."""

    filters_changed = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._filters = SongFilters()
        self._page = 1
        self._page_size = config.PAGE_SIZE_DEFAULT
        self._view_mode = "table"
        self._loading = False

        self._load_preferences()
        self._build_ui()

        # busca instantânea com debounce
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(280)
        self._search_timer.timeout.connect(self._apply_search_text)
        self._search_edit.textChanged.connect(
            lambda _text: self._search_timer.start()
        )

        window.data_changed.connect(self._on_data_changed)
        window.theme_changed.connect(self._on_theme_changed)

        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------ preferências

    def _load_preferences(self) -> None:
        try:
            from ...services.settings_service import SettingsService

            settings = SettingsService()
            self._page_size = int(settings.get("page_size", self._page_size))
            view = str(settings.get("library_view", "table"))
            self._view_mode = view if view in VIEW_MODES else "table"
            hidden = settings.get("library_hidden_columns") or []
            self._hidden_columns = {str(key) for key in hidden}
        except Exception:
            logger.exception("Falha ao ler preferências da biblioteca")
            self._hidden_columns = set()

    def _save_preferences(self) -> None:
        try:
            from ...services.settings_service import SettingsService

            SettingsService().update(
                {
                    "library_view": self._view_mode,
                    "library_hidden_columns": sorted(self._hidden_columns),
                    "page_size": self._page_size,
                }
            )
        except Exception:
            logger.exception("Falha ao salvar preferências da biblioteca")

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(12)

        # --- cabeçalho ---
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Biblioteca")
        title.setObjectName("pageTitle")
        self._subtitle = QLabel("Todas as músicas cadastradas")
        self._subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(self._subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        # cadastro rápido
        self._new_song_button = QPushButton("Nova música")
        self._new_song_button.setObjectName("primary")
        self._new_song_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_song_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_song_button.clicked.connect(self.open_new_song_dialog)
        header.addWidget(self._new_song_button)

        # alternância de visões
        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        self._view_buttons: dict[str, QPushButton] = {}
        for mode, icon_name, tooltip in (
            ("table", "table", "Visualização em tabela"),
            ("list", "list", "Lista compacta"),
            ("cards", "grid", "Cards com capas"),
        ):
            button = QPushButton()
            button.setObjectName("viewToggle")
            button.setCheckable(True)
            button.setIcon(icons.icon(icon_name, theme.color("text_muted"), 16))
            button.setToolTip(tooltip)
            button.setFixedSize(36, 34)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, m=mode: self.set_view_mode(m))
            self._view_group.addButton(button)
            self._view_buttons[mode] = button
            header.addWidget(button)

        header.addSpacing(10)

        # colunas personalizáveis
        self._columns_button = QPushButton("Colunas")
        self._columns_button.setIcon(
            icons.icon("filter", theme.color("text_muted"), 15)
        )
        self._columns_button.setToolTip(
            "Escolher quais colunas são exibidas na tabela"
        )
        self._columns_button.clicked.connect(self._show_columns_menu)
        header.addWidget(self._columns_button)

        # importar/exportar (Etapa 10)
        self._import_button = QPushButton("Importar")
        self._import_button.setIcon(
            icons.icon("upload", theme.color("text_muted"), 15)
        )
        self._import_button.setToolTip(
            "Importar músicas de um arquivo CSV ou Excel"
        )
        self._import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_button.clicked.connect(self._import_library)
        header.addWidget(self._import_button)

        self._export_button = QPushButton("Exportar")
        self._export_button.setIcon(
            icons.icon("download", theme.color("text_muted"), 15)
        )
        self._export_button.setToolTip(
            "Exportar as músicas filtradas para CSV ou Excel"
        )
        self._export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._export_button.clicked.connect(self._export_library)
        header.addWidget(self._export_button)

        root.addLayout(header)

        # --- barra de busca + seleção ---
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        self._search_input = QFrame()
        self._search_input.setObjectName("card")
        search_layout = QHBoxLayout(self._search_input)
        search_layout.setContentsMargins(14, 0, 8, 0)
        search_layout.setSpacing(8)

        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("searchInput")
        self._search_edit.setPlaceholderText(
            "Buscar por título, artista, álbum, compositor, CD… (Ctrl+F)"
        )
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedHeight(38)

        # sugestões: histórico de buscas anteriores
        self._search_history_model = QStringListModel(self)
        history_completer = QCompleter(
            self._search_history_model, self._search_edit
        )
        history_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        history_completer.setCompletionMode(
            QCompleter.CompletionMode.PopupCompletion
        )
        self._search_edit.setCompleter(history_completer)

        search_layout.addWidget(self._search_edit)

        clear_button = QPushButton("Limpar")
        clear_button.setObjectName("ghost")
        clear_button.setToolTip("Limpar a busca e os filtros")
        clear_button.clicked.connect(self.clear_filters)
        search_layout.addWidget(clear_button)
        toolbar.addWidget(self._search_input, 1)

        # barra de ações em lote (aparece com seleção múltipla)
        self._selection_bar = QWidget()
        selection_layout = QHBoxLayout(self._selection_bar)
        selection_layout.setContentsMargins(0, 0, 0, 0)
        selection_layout.setSpacing(8)

        self._selection_label = QLabel("0 selecionadas")
        self._selection_label.setObjectName("sectionTitle")
        selection_layout.addWidget(self._selection_label)

        self._btn_favorite = QPushButton("Favoritar")
        self._btn_favorite.setIcon(icons.icon("star", theme.color("amber"), 15))
        self._btn_unfavorite = QPushButton("Remover favoritos")
        self._btn_delete = QPushButton("Excluir")
        self._btn_delete.setObjectName("danger")
        self._btn_delete.setIcon(icons.icon("trash", "#ff8f8f", 15))
        for button in (self._btn_favorite, self._btn_unfavorite, self._btn_delete):
            button.clicked.connect(self._on_batch_action)
            selection_layout.addWidget(button)

        self._selection_bar.hide()
        toolbar.addWidget(self._selection_bar)
        root.addLayout(toolbar)

        # --- filtros avançados + buscas salvas (Etapa 6) ---
        self._filter_bar = FilterBar()
        self._filter_bar.filters_applied.connect(self._on_filters_applied)
        self._filter_bar.filters_provider = lambda: self._filters.to_dict()
        root.addWidget(self._filter_bar)

        # --- visões ---
        self._stack = QStackedWidget()

        # tabela
        self._table = QTableView()
        self._table_model = SongTableModel(self)
        self._table.setModel(self._table_model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(False)  # ordenação via reconsulta (servidor)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(36)
        self._table.setShowGrid(False)
        self._table.setIconSize(QSize(15, 15))
        header_view = self._table.horizontalHeader()
        header_view.setStretchLastSection(False)
        header_view.setSectionsMovable(True)
        header_view.setHighlightSections(False)
        header_view.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header_view.sectionClicked.connect(self._on_header_clicked)
        for logical, (key, _name, width, _right) in enumerate(COLUMNS):
            self._table.setColumnWidth(logical, width)
        self._table_model.apply_visibility(self._table)
        self._table.doubleClicked.connect(self._on_double_clicked)
        self._table.selectionModel().selectionChanged.connect(
            self._on_selection_changed
        )
        self._stack.addWidget(self._table)
        # lista compacta
        self._list = QListView()
        self._list.setObjectName("compactList")
        self._visual_model = SongVisualModel(self)
        self._list_delegate = SongItemDelegate("list", self._list)
        self._list.setModel(self._visual_model)
        self._list.setItemDelegate(self._list_delegate)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._list.setIconSize(QSize(34, 34))
        self._list.setUniformItemSizes(True)
        self._list.setSpacing(2)
        self._list.setMouseTracking(True)
        self._stack.addWidget(self._list)

        # cards
        self._cards = QListView()
        self._cards.setViewMode(QListView.ViewMode.IconMode)
        self._cards.setMovement(QListView.Movement.Static)
        self._cards.setResizeMode(QListView.ResizeMode.Adjust)
        self._cards.setWrapping(True)
        self._cards.setSpacing(12)
        self._cards.setGridSize(QSize(194, 252))
        self._cards.setIconSize(QSize(140, 140))
        self._cards.setModel(self._visual_model)
        self._cards_delegate = SongItemDelegate("cards", self._cards)
        self._cards.setItemDelegate(self._cards_delegate)
        self._cards.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._cards.setWordWrap(True)
        self._cards.setMouseTracking(True)
        self._stack.addWidget(self._cards)

        # seleção e duplo-clique também nas visões de lista/cards
        for view in (self._list, self._cards):
            view.selectionModel().selectionChanged.connect(
                self._on_selection_changed
            )
            view.doubleClicked.connect(self._on_item_double_clicked)

        # menu de contexto nas 3 visões (editar/favoritar/excluir)
        for view in (self._table, self._list, self._cards):
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(self._show_context_menu)

        # estado vazio
        self._empty = QLabel()
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._stack.addWidget(self._empty)

        root.addWidget(self._stack, 1)

        # --- paginação ---
        self._pagination = PaginationBar()
        self._pagination.page_changed.connect(self._on_page_changed)
        self._pagination.page_size_changed.connect(self._on_page_size_changed)
        root.addWidget(self._pagination)

        # atalhos de seleção
        shortcut_select_all = QShortcut(QKeySequence.StandardKey.SelectAll, self)
        shortcut_select_all.activated.connect(self._table.selectAll)

        self.set_view_mode(self._view_mode, save=False)

    # ------------------------------------------------------------ carregamento

    def refresh(self) -> None:
        """Recarrega a página atual com os filtros atuais."""
        if self._loading:
            return
        self._loading = True
        try:
            with session_scope() as session:
                repo = SongRepository(session)
                total = repo.count(self._filters)

            # corrige a página se o total encolheu (ex.: exclusões)
            pages = max(1, (total + self._page_size - 1) // self._page_size)
            if self._page > pages:
                self._page = pages

            self._filters.offset = (self._page - 1) * self._page_size
            self._filters.limit = self._page_size

            with session_scope() as session:
                rows = SongRepository(session).page(self._filters)

            self._table_model.set_rows(rows)
            self._visual_model.set_rows(rows)
            self._pagination.update_state(total, self._page, self._page_size)

            filtering = bool(self._filters.text and self._filters.text.strip())
            if total == 0:
                if self._is_filtering():
                    self._empty.setText(
                        "Nenhuma música encontrada para os filtros atuais."
                    )
                else:
                    self._empty.setText(
                        "Nenhuma música cadastrada ainda. "
                        "Use a opção de importar ou cadastre uma música."
                    )
                self._stack.setCurrentWidget(self._empty)
            else:
                self._stack.setCurrentIndex(self._view_index())

            self._update_subtitle(total, filtering)
            self._on_selection_changed()
            self._update_search_suggestions()
        except Exception:
            logger.exception("Falha ao carregar a biblioteca")
            self._window.show_message("Erro ao carregar a biblioteca", 4000)
        finally:
            self._loading = False

    def _update_subtitle(self, total: int, filtering: bool) -> None:
        count = f"{total:,}".replace(",", ".")
        if filtering:
            self._subtitle.setText(f"{count} resultado(s) para a busca atual")
        else:
            self._subtitle.setText(f"{count} música(s) na coleção")

    def _is_filtering(self) -> bool:
        f = self._filters
        return bool(
            (f.text and f.text.strip())
            or f.artist_id or f.album_id or f.genre_id or f.cd_id
            or f.hard_drive_id or f.year or f.media_type or f.format
            or f.favorite is not None
        )

    # ------------------------------------------------------------ busca

    def _apply_search_text(self) -> None:
        text = self._search_edit.text()
        if (self._filters.text or "") == text:
            return
        self._filters.text = text
        self._page = 1
        self.filters_changed.emit()
        self.refresh()
        self._record_search_history(text)

    @staticmethod
    def _record_search_history(text: str) -> None:
        text = text.strip()
        if len(text) < 3:
            return
        from ...services.search_service import SearchService

        SearchService().record(text)

    def _update_search_suggestions(self) -> None:
        """Atualiza as sugestões do campo de busca (histórico recente)."""
        try:
            from ...services.search_service import SearchService

            self._search_history_model.setStringList(SearchService().history(20))
        except Exception:  # noqa: BLE001
            logger.debug("Não foi possível carregar sugestões de busca")

    def focus_search(self) -> None:
        self._search_edit.setFocus()
        self._search_edit.selectAll()

    def clear_filters(self) -> None:
        """Limpa busca e filtros rapidamente."""
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._filters = SongFilters(
            sort_field=self._filters.sort_field,
            sort_desc=self._filters.sort_desc,
        )
        self._filter_bar.apply_to(self._filters)
        self._page = 1
        self.filters_changed.emit()
        self.refresh()

    def _on_filters_applied(self, data: dict) -> None:
        """Filtros combinados vindos da barra de filtros (Etapa 6).

        - os campos da barra são SEMPRE redefinidos pelo dicionário recebido
          (voltar para "Todos" limpa o filtro);
        - campos extras (texto, CD, HD…) só mudam se vierem no dicionário
          (ex.: carregar uma busca salva completa);
        - ordenação/paginação são mantidas.
        """
        for key in (
            "artist_id", "album_id", "genre_id", "media_type", "year", "favorite"
        ):
            setattr(self._filters, key, data.get(key))
        for key, value in data.items():
            if key in ("sort_field", "sort_desc", "offset", "limit"):
                continue
            if hasattr(self._filters, key):
                setattr(self._filters, key, value)
        if "text" in data:
            self._search_edit.blockSignals(True)
            self._search_edit.setText(str(data.get("text") or ""))
            self._search_edit.blockSignals(False)
        self._page = 1
        self.filters_changed.emit()
        self.refresh()

    def apply_filters(self, **kwargs) -> None:
        """Aplica filtros vindos de outras páginas (artista, álbum, CD…)."""
        for key, value in kwargs.items():
            if hasattr(self._filters, key):
                setattr(self._filters, key, value)
        self._page = 1
        if kwargs.get("text") is not None:
            self._search_edit.blockSignals(True)
            self._search_edit.setText(str(kwargs.get("text") or ""))
            self._search_edit.blockSignals(False)
        self._filter_bar.apply_to(self._filters)
        self.filters_changed.emit()
        self.refresh()

    def current_filters(self) -> SongFilters:
        return self._filters

    # ------------------------------------------------------------ paginação

    def _on_page_changed(self, page: int) -> None:
        self._page = page
        self.refresh()

    def _on_page_size_changed(self, size: int) -> None:
        self._page_size = size
        self._page = 1
        self._save_preferences()
        self.refresh()

    def set_page_size(self, size: int) -> None:
        """Aplica o tamanho de página definido na página de Configurações."""
        if size == self._page_size:
            return
        self._on_page_size_changed(size)

    # ------------------------------------------------------------ ordenação

    def _on_header_clicked(self, section: int) -> None:
        key = COLUMN_KEYS[section] if 0 <= section < len(COLUMN_KEYS) else "title"
        if self._filters.sort_field == key:
            self._filters.sort_desc = not self._filters.sort_desc
        else:
            self._filters.sort_field = key
            self._filters.sort_desc = False
        self._page = 1
        self._update_sort_indicator()
        self.refresh()

    def _update_sort_indicator(self) -> None:
        from PySide6.QtCore import Qt as _Qt

        try:
            section = COLUMN_KEYS.index(self._filters.sort_field)
        except ValueError:
            section = 1
        order = (
            _Qt.SortOrder.DescendingOrder if self._filters.sort_desc
            else _Qt.SortOrder.AscendingOrder
        )
        self._table.horizontalHeader().setSortIndicator(section, order)
        self._table.horizontalHeader().setSortIndicatorShown(True)

    # ------------------------------------------------------------ visões

    def set_view_mode(self, mode: str, save: bool = True) -> None:
        if mode not in VIEW_MODES:
            mode = "table"
        self._view_mode = mode
        button = self._view_buttons.get(mode)
        if button is not None and not button.isChecked():
            button.setChecked(True)

        # cores dos ícones dos toggles
        for name, btn in self._view_buttons.items():
            active = btn.isChecked()
            color = theme.color("accent_text") if active else theme.color("text_muted")
            icon_name = {"table": "table", "list": "list", "cards": "grid"}[name]
            btn.setIcon(icons.icon(icon_name, color, 16))

        self._columns_button.setVisible(mode == "table")

        if not self._loading:
            total = self._pagination._total
            if total == 0:
                self._stack.setCurrentWidget(self._empty)
            else:
                self._stack.setCurrentIndex(self._view_index())

        if mode == "list":
            self._list.setFocus()
        elif mode == "cards":
            self._cards.setFocus()

        if save:
            self._save_preferences()

    def _view_index(self) -> int:
        return {"table": 0, "list": 1, "cards": 2}.get(self._view_mode, 0)

    # ------------------------------------------------------------ colunas

    def _show_columns_menu(self) -> None:
        menu = QMenu(self)
        for key, label, _width, _right in COLUMNS:
            if key == "favorite":
                continue
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(not self._table_model.is_hidden(key))
            action.toggled.connect(lambda checked, k=key: self._set_column_hidden(k, not checked))
            menu.addAction(action)
        menu.addSeparator()
        reset = QAction("Restaurar padrão", menu)
        reset.triggered.connect(self._reset_columns)
        menu.addAction(reset)
        menu.exec(self._columns_button.mapToGlobal(
            self._columns_button.rect().bottomLeft()
        ))

    def _set_column_hidden(self, key: str, hidden: bool) -> None:
        self._table_model.set_hidden(key, hidden)
        if hidden:
            self._hidden_columns.add(key)
        else:
            self._hidden_columns.discard(key)
        self._table_model.apply_visibility(self)
        self._save_preferences()

    def _reset_columns(self) -> None:
        self._hidden_columns = set()
        for key in list(self._table_model.hidden_keys()):
            self._table_model.set_hidden(key, False)
        self._table_model.apply_visibility(self)
        self._save_preferences()

    # ------------------------------------------------------------ seleção

    def _selected_song_ids(self) -> list[int]:
        """IDs selecionados na visão ativa (tabela, lista ou cards)."""
        view = self._stack.currentWidget()
        if view not in (self._table, self._list, self._cards):
            return []
        selection = view.selectionModel()
        if selection is None:
            return []
        indexes = selection.selectedRows() if view is self._table else selection.selectedIndexes()
        return self._collect_ids(indexes)

    def _collect_ids(self, indexes) -> list[int]:
        model = self._table_model if self._stack.currentWidget() is self._table else self._visual_model
        ids: list[int] = []
        for index in indexes:
            row = model.row_at(index)
            if row is not None and row.id not in ids:
                ids.append(row.id)
        return ids

    def _on_selection_changed(self, *_args) -> None:
        count = len(self._selected_song_ids())
        self._selection_label.setText(f"{count} selecionada(s)")
        self._selection_bar.setVisible(count > 0)

    def _on_batch_action(self) -> None:
        sender = self.sender()
        ids = self._selected_song_ids()
        if not ids or sender is None:
            return
        try:
            if sender is self._btn_favorite:
                self._apply_favorite(ids, True)
            elif sender is self._btn_unfavorite:
                self._apply_favorite(ids, False)
            elif sender is self._btn_delete:
                self._apply_delete(ids)
        except Exception:
            logger.exception("Falha na ação em lote")
            self._window.show_message("Erro ao executar a ação", 4000)

    # ------------------------------------------------------------ ações

    def _apply_favorite(self, ids: list[int], favorite: bool) -> None:
        from ...services.music_service import MusicService

        MusicService().set_favorite(ids, favorite)
        verb = "favoritada(s)" if favorite else "desfavoritada(s)"
        self._window.show_message(f"{len(ids)} música(s) {verb}")
        self._window.notify_data_changed("songs")

    def _apply_delete(self, ids: list[int]) -> None:
        if not self._confirm_delete(len(ids)):
            return
        from ...services.music_service import MusicService

        MusicService().delete_songs(ids)
        self._window.show_message(f"{len(ids)} música(s) excluída(s)")
        self._window.notify_data_changed("songs")

    def _show_context_menu(self, pos) -> None:
        """Menu de contexto: editar / favoritar / excluir (nas 3 visões)."""
        view = self.sender()
        if view is None:
            return
        index = view.indexAt(pos)
        if index.isValid():
            selection = view.selectionModel()
            if selection is not None and not selection.isSelected(index):
                if view is self._table:
                    view.selectRow(index.row())
                else:
                    from PySide6.QtCore import QItemSelectionModel

                    selection.select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )
        ids = self._selected_song_ids()
        if not ids:
            return

        menu = QMenu(self)
        if len(ids) == 1:
            edit_action = QAction(
                icons.icon("edit", theme.color("text_muted"), 15),
                "Editar música…", menu,
            )
            edit_action.triggered.connect(
                lambda: self.open_edit_dialog(ids[0])
            )
            menu.addAction(edit_action)
            menu.addSeparator()

        favorite_action = QAction(
            icons.icon("star", theme.color("amber"), 15),
            f"Favoritar ({len(ids)})", menu,
        )
        favorite_action.triggered.connect(lambda: self._apply_favorite(ids, True))
        menu.addAction(favorite_action)

        unfavorite_action = QAction(
            icons.icon("star", theme.color("text_muted"), 15),
            "Remover dos favoritos", menu,
        )
        unfavorite_action.triggered.connect(
            lambda: self._apply_favorite(ids, False)
        )
        menu.addAction(unfavorite_action)

        menu.addSeparator()
        delete_action = QAction(
            icons.icon("trash", theme.color("red"), 15),
            f"Excluir ({len(ids)})…", menu,
        )
        delete_action.triggered.connect(lambda: self._apply_delete(ids))
        menu.addAction(delete_action)

        menu.exec(view.viewport().mapToGlobal(pos))

    def _confirm_delete(self, count: int) -> bool:
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.warning(
            self,
            "Excluir músicas",
            f"Excluir {count} música(s) da coleção?\n\n"
            "Os registros serão removidos do banco. "
            "Os arquivos de áudio NÃO serão apagados.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ------------------------------------------------------------ interações

    def _on_double_clicked(self, index: QModelIndex) -> None:
        self._open_edit_for(self._table_model.song_id_at(index))

    def _on_item_double_clicked(self, index: QModelIndex) -> None:
        view = self.sender()
        model = view.model() if view is not None else None
        if isinstance(model, SongVisualModel):
            row = model.row_at(index)
            self._open_edit_for(row.id if row else None)

    def _open_edit_for(self, song_id: int | None) -> None:
        if song_id is None:
            return
        method = getattr(self, "open_edit_dialog", None)
        if callable(method):
            method(song_id)

    def _on_data_changed(self, _entity: str) -> None:
        # dados mudaram: atualiza combos de filtros e buscas salvas
        try:
            self._filter_bar.refresh_options()
        except Exception:  # noqa: BLE001
            logger.debug("Falha ao atualizar opções de filtros")

    def _on_theme_changed(self) -> None:
        self._filter_bar.refresh_icons()
        for mode, button in self._view_buttons.items():
            active = button.isChecked()
            color = theme.color("accent_text") if active else theme.color("text_muted")
            icon_name = {"table": "table", "list": "list", "cards": "grid"}[mode]
            button.setIcon(icons.icon(icon_name, color, 16))
        self._columns_button.setIcon(icons.icon("filter", theme.color("text_muted"), 15))
        self._import_button.setIcon(icons.icon("upload", theme.color("text_muted"), 15))
        self._export_button.setIcon(icons.icon("download", theme.color("text_muted"), 15))
        self._btn_favorite.setIcon(icons.icon("star", theme.color("amber"), 15))
        self._btn_delete.setIcon(icons.icon("trash", theme.color("red"), 15))

    def on_activated(self) -> None:
        self.refresh()

    # ------------------------------------------------------------ cadastro/edição

    def open_new_song_dialog(self) -> None:
        """Abre o diálogo de cadastro de música (Etapa 5)."""
        from ..dialogs.song_dialog import SongDialog

        dialog = SongDialog(self._window, song_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("songs")

    def open_edit_dialog(self, song_id: int | None) -> None:
        """Abre o diálogo de edição da música (duplo-clique)."""
        if song_id is None:
            return
        from ..dialogs.song_dialog import SongDialog

        dialog = SongDialog(self._window, song_id=song_id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("songs")

    # ------------------------------------------------------------ import/export

    def open_import_dialog(self) -> None:
        """Abre o seletor de arquivo e o preview de importação."""
        from PySide6.QtWidgets import QFileDialog

        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Importar músicas",
            "",
            "Arquivos de dados (*.csv *.xlsx);;CSV (*.csv);;"
            "Excel (*.xlsx);;Todos os arquivos (*)",
        )
        if not path:
            return
        from ..dialogs.import_dialog import ImportDialog

        dialog = ImportDialog(self._window, path, parent=self)
        if dialog.exec():
            self._page = 1
            self.refresh()

    def _import_library(self) -> None:
        self.open_import_dialog()

    def _export_library(self) -> None:
        """Exporta as músicas (com os filtros atuais) para CSV ou Excel."""
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        path, selected = QFileDialog.getSaveFileName(
            self,
            "Exportar músicas",
            "biblioteca.csv",
            "CSV (*.csv);;Excel (*.xlsx)",
        )
        if not path:
            return
        is_excel = path.lower().endswith((".xlsx", ".xlsm")) or (
            "Excel" in selected and not path.lower().endswith(".csv")
        )
        if is_excel and not path.lower().endswith((".xlsx", ".xlsm")):
            path += ".xlsx"
        elif not is_excel and not path.lower().endswith(".csv"):
            path += ".csv"

        try:
            from ...services.import_export_service import ImportExportService

            service = ImportExportService()
            rows = service.collect(self._filters)
            if not rows:
                self._window.show_message(
                    "Nenhuma música para exportar com os filtros atuais.",
                    4000,
                )
                return
            if is_excel:
                count = service.export_excel(path, rows)
            else:
                count = service.export_csv(path, rows)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao exportar para %s", path)
            self._window.show_message("Erro ao exportar o arquivo.", 4000)
            return
        self._window.show_message(
            f"{count} música(s) exportada(s) para {Path(path).name}"
        )
