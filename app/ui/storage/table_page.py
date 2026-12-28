"""Página de tabela genérica (visões de CDs, HDs e similares).

Fornece: cabeçalho com título/ação, busca com debounce, tabela ordenável,
menu de contexto, estado vazio e API padrão (``refresh``/``on_activated``/
``focus_search``). As páginas concretas informam colunas, provedor de
linhas e as ações (nova/editar/favoritar/excluir).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import icons, theme

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Column:
    """Coluna da tabela: chave do dado, cabeçalho e alinhamento."""

    key: str
    header: str
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft
    width: int = 140


class _RowModel(QAbstractTableModel):
    """Modelo genérico: linhas são dicts (ou objetos com ``__dict__``)."""

    def __init__(self, columns: Sequence[Column], parent=None):
        super().__init__(parent)
        self._columns = list(columns)
        self._rows: list[Any] = []

    def set_rows(self, rows: Sequence[Any]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def set_columns(self, columns: Sequence[Column]) -> None:
        """Troca as colunas (ex.: tipo de entidade muda na página)."""
        self.beginResetModel()
        self._columns = list(columns)
        self.endResetModel()

    @property
    def rows(self) -> list[Any]:
        return self._rows

    def row_at(self, proxy_row: int, proxy) -> Any | None:
        if proxy_row < 0 or proxy_row >= len(self._rows):
            return None
        return self._rows[proxy_row]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self._columns)
        ):
            return self._columns[section].header
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = self._columns[index.column()]
        value = getattr(row, column.key, None)
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if value is None:
                return ""
            if isinstance(value, bool):
                return "Sim" if value else "Não"
            return str(value)
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(column.align)
        if role == Qt.ItemDataRole.ToolTipRole and value:
            return str(value)
        return None


class EntityTablePage(QWidget):
    """Base de páginas em tabela (CDs, HDs, etc.)."""

    def __init__(
        self,
        window,
        *,
        title: str,
        subtitle: str,
        columns: Sequence[Column],
        search_placeholder: str,
        rows_provider: Callable[[str], Sequence[Any]],
        unit: str = "registro(s)",
        parent=None,
    ):
        super().__init__(parent)
        self._window = window
        self._columns = list(columns)
        self._rows_provider = rows_provider
        self._unit = unit
        self._text = ""
        self._loading = False
        self._title_text = title
        self._subtitle_base = subtitle

        self._build_ui(search_placeholder)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(280)
        self._search_timer.timeout.connect(self._apply_search)
        self._search_edit.textChanged.connect(lambda _t: self._search_timer.start())

        window.theme_changed.connect(self._on_theme_changed)

        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------ construção

    def _build_ui(self, search_placeholder: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel(self._title_text)
        title.setObjectName("pageTitle")
        self._subtitle = QLabel(self._subtitle_base)
        self._subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(self._subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        search_frame = QFrame()
        search_frame.setObjectName("card")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(14, 0, 8, 0)
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("searchInput")
        self._search_edit.setPlaceholderText(search_placeholder)
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedHeight(38)
        search_layout.addWidget(self._search_edit)
        root.addWidget(search_frame)

        self._stack = QStackedWidget()
        self._empty = QLabel()
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._stack.addWidget(self._empty)

        self._table = QTableView()
        self._table.setObjectName("entityTable")
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(36)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._show_context_menu)

        self._model = _RowModel(self._columns, self._table)
        self._proxy = QSortFilterProxyModel(self._table)
        self._proxy.setSourceModel(self._model)
        self._proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._table.setModel(self._proxy)
        self._table.sortByColumn(0, Qt.SortOrder.AscendingOrder)

        header_view = self._table.horizontalHeader()
        header_view.setStretchLastSection(True)
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i, column in enumerate(self._columns):
            self._table.setColumnWidth(i, column.width)
        self._stack.addWidget(self._table)
        root.addWidget(self._stack, 1)

    # ------------------------------------------------------------ dados

    def refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        try:
            rows = list(self._rows_provider(self._text))
            self._model.set_rows(rows)

            total = len(rows)
            count = f"{total:,}".replace(",", ".")
            self._subtitle.setText(
                f"{count} {self._unit} para a busca atual"
                if self._text
                else f"{count} {self._unit}"
            )

            if total == 0:
                if self._text:
                    self._empty.setText("Nenhum registro encontrado para a busca.")
                else:
                    self._empty.setText(
                        "Nenhum registro cadastrado ainda.\n"
                        "Use o botão de novo cadastro para começar."
                    )
                self._stack.setCurrentWidget(self._empty)
            else:
                self._stack.setCurrentWidget(self._table)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar %s", self._title_text)
            self._window.show_message(
                f"Erro ao carregar {self._title_text.lower()}", 4000
            )
        finally:
            self._loading = False

    def _apply_search(self) -> None:
        text = self._search_edit.text()
        if text == self._text:
            return
        self._text = text
        self.refresh()

    # ------------------------------------------------------------ interações

    def _current_row(self) -> Any | None:
        index = self._table.currentIndex()
        if not index.isValid():
            return None
        source = self._proxy.mapToSource(index)
        return self._model.row_at(source.row(), self._proxy)

    def _show_context_menu(self, pos) -> None:
        index = self._table.indexAt(pos)
        if not index.isValid():
            return
        if not self._table.selectionModel().isSelected(index):
            self._table.setCurrentIndex(index)
        row = self._current_row()
        if row is None:
            return

        menu = QMenu(self)

        def add(label: str, icon_name: str, slot) -> QAction:
            action = QAction(
                icons.icon(icon_name, theme.color("text_muted"), 15), label, menu
            )
            action.triggered.connect(slot)
            menu.addAction(action)
            return action

        self._fill_context_menu(menu, add, row)
        menu.exec(self._table.viewport().mapToGlobal(pos))

    def _fill_context_menu(self, menu: QMenu, add, row) -> None:  # noqa: ARG002
        """Sobrescrito pelas páginas concretas."""

    # ------------------------------------------------------------ API

    def focus_search(self) -> None:
        self._search_edit.setFocus()
        self._search_edit.selectAll()

    def on_activated(self) -> None:
        self.refresh()

    def _on_theme_changed(self) -> None:
        self._table.viewport().update()

    def set_primary_button(self, button: QPushButton) -> None:
        """Anexa o botão de novo cadastro ao cabeçalho (chamado pela página)."""
        self.add_header_widget(button)

    def add_header_widget(self, widget: QWidget, index: int = 2) -> None:
        """Insere um widget à direita do cabeçalho da página."""
        layout = self.layout()
        if layout is None:
            return
        header_layout = layout.itemAt(0).layout()
        if header_layout is not None:
            header_layout.insertWidget(index, widget)

    def set_columns(self, columns: Sequence[Column]) -> None:
        """Troca as colunas da tabela (páginas com visões alternáveis)."""
        self._columns = list(columns)
        self._model.set_columns(self._columns)
        header_view = self._table.horizontalHeader()
        for i, column in enumerate(self._columns):
            self._table.setColumnWidth(i, column.width)
        header_view.setStretchLastSection(True)
