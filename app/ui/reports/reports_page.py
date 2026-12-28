"""Página de Relatórios: indicadores gerais + relatórios com barras.

- cartões de indicadores (totais, duração, favoritos);
- seletor de relatório (artistas, gêneros, anos, álbuns, CDs, HDs);
- tabela com coluna de percentual desenhada como barra proporcional;
- tudo recalculado a cada ``refresh()`` (somente leitura).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...services.report_service import REPORTS, ReportService
from .. import theme
from ..storage.table_page import Column, _RowModel

logger = logging.getLogger(__name__)

KPI_ITEMS = [
    ("songs", "Músicas"),
    ("artists", "Artistas"),
    ("albums", "Álbuns"),
    ("genres", "Gêneros"),
    ("cds", "CDs"),
    ("hard_drives", "HDs"),
    ("favorites", "Favoritos"),
    ("duration_text", "Duração total"),
]

REPORT_COLUMNS = [
    Column("label", "Item", width=420),
    Column("value", "Quantidade", Qt.AlignmentFlag.AlignRight, 130),
    Column("percent", "% do total", Qt.AlignmentFlag.AlignLeft, 320),
]


class _ReportRow:
    """Linha do relatório com percentual calculado."""

    __slots__ = ("label", "value", "percent")

    def __init__(self, label: str, value: int, total: int):
        self.label = label
        self.value = value
        self.percent = (value / total * 100.0) if total else 0.0


class BarDelegate(QStyledItemDelegate):
    """Desenha o percentual como barra horizontal proporcional."""

    BAR_HEIGHT = 14

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,  # noqa: N802
              index) -> None:
        row = index.data(Qt.ItemDataRole.UserRole)
        percent = float(row.percent) if row is not None else 0.0

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = option.rect.adjusted(8, 9, -8, -9)
        track = QRectF(rect.left(), rect.top() + (rect.height() - self.BAR_HEIGHT) / 2,
                       max(4.0, rect.width() - 56), float(self.BAR_HEIGHT))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.color("card_hover")))
        painter.drawRoundedRect(track, 4, 4)

        fill_width = track.width() * min(percent, 100.0) / 100.0
        if fill_width > 1:
            fill = QRectF(track.left(), track.top(), fill_width, track.height())
            painter.setBrush(QColor(theme.color("accent")))
            painter.drawRoundedRect(fill, 4, 4)

        painter.setPen(QColor(theme.color("text_muted")))
        painter.drawText(
            QRectF(track.right() + 8, rect.top(), 44, rect.height()),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            f"{percent:.1f}%",
        )
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return QSize(320, 34)


class ReportsPage(QWidget):
    """Página de relatórios da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._service = ReportService()
        self._report_key = REPORTS[0][0]
        self._rows: list[_ReportRow] = []
        self._loading = False

        self._build_ui()
        window.theme_changed.connect(self._on_theme_changed)
        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Relatórios")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Panorama geral da coleção musical")
        subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        # --- indicadores ---
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpis: dict[str, QLabel] = {}
        for key, label in KPI_ITEMS:
            card = QFrame()
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 12, 16, 12)
            card_layout.setSpacing(2)
            value_label = QLabel("—")
            value_label.setObjectName("pageTitle")
            value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            name_label = QLabel(label)
            name_label.setObjectName("pageSubtitle")
            name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(value_label)
            card_layout.addWidget(name_label)
            kpi_row.addWidget(card, 1)
            self._kpis[key] = value_label
        root.addLayout(kpi_row)

        # --- seletor + tabela ---
        selector = QHBoxLayout()
        selector.addWidget(QLabel("Relatório:"))
        self._combo = QComboBox()
        for key, label in REPORTS:
            self._combo.addItem(label, key)
        self._combo.setMinimumWidth(300)
        self._combo.currentIndexChanged.connect(self._on_report_changed)
        selector.addWidget(self._combo)
        selector.addStretch(1)
        root.addLayout(selector)

        table_card = QFrame()
        table_card.setObjectName("card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(8, 8, 8, 8)

        self._table = QTableView()
        self._table.setObjectName("entityTable")
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._model = _RowModel(REPORT_COLUMNS, self._table)
        self._table.setModel(self._model)
        self._table.setItemDelegateForColumn(2, BarDelegate(self._table))
        header_view = self._table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(2, 340)
        table_layout.addWidget(self._table)
        root.addWidget(table_card, 1)

        self._empty = QLabel("Nenhum dado disponível para este relatório.")
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.hide()
        root.addWidget(self._empty, 1)

    # ------------------------------------------------------------ dados

    def refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        try:
            kpis = self._service.kpis()
            for key, label in KPI_ITEMS:  # noqa: ARG005
                value = kpis.get(key, "—")
                self._kpis[key].setText(
                    f"{value:,}".replace(",", ".")
                    if isinstance(value, int)
                    else str(value)
                )

            raw = self._service.rows(self._report_key)
            total = sum(value for _label, value in raw)
            self._rows = [
                _ReportRow(label, value, total) for label, value in raw
            ]
            self._model.set_rows(self._rows)

            has_rows = bool(self._rows)
            self._table.setVisible(has_rows)
            self._empty.setVisible(not has_rows)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao gerar relatórios")
            self._window.show_message("Erro ao gerar o relatório", 4000)
        finally:
            self._loading = False

    def _on_report_changed(self, index: int) -> None:
        key = self._combo.itemData(index)
        if key is None or key == self._report_key:
            return
        self._report_key = str(key)
        self.refresh()

    # ------------------------------------------------------------ API

    def on_activated(self) -> None:
        self.refresh()

    def focus_search(self) -> None:
        """Sem caixa de busca nesta página."""
        return None

    def _on_theme_changed(self) -> None:
        self._table.viewport().update()
