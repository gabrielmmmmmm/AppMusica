"""Barra de paginação (primeira/anterior/próxima/última + tamanho de página)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from .. import icons, theme
from ...core import config


class PaginationBar(QWidget):
    """Controle de navegação entre páginas da biblioteca."""

    page_changed = Signal(int)          # nova página (1-based)
    page_size_changed = Signal(int)     # novo tamanho de página

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._total = 0
        self._page = 1
        self._page_size = config.PAGE_SIZE_DEFAULT

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(6)

        self._btn_first = self._nav_button("«", "Primeira página")
        self._btn_prev = self._nav_button("‹", "Página anterior")
        self._btn_next = self._nav_button("›", "Próxima página")
        self._btn_last = self._nav_button("»", "Última página")

        self._page_label = QLabel("Página 1 de 1")
        self._page_label.setObjectName("hint")
        self._page_label.setMinimumWidth(110)
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._summary_label = QLabel("")
        self._summary_label.setObjectName("hint")

        for widget in (self._btn_first, self._btn_prev, self._page_label,
                       self._btn_next, self._btn_last):
            layout.addWidget(widget)

        layout.addStretch(1)
        layout.addWidget(self._summary_label)
        layout.addSpacing(16)

        size_label = QLabel("Itens por página:")
        size_label.setObjectName("hint")
        layout.addWidget(size_label)

        self._size_combo = QComboBox()
        for size in config.PAGE_SIZE_CHOICES:
            self._size_combo.addItem(str(size), size)
        index = self._size_combo.findData(self._page_size)
        if index >= 0:
            self._size_combo.setCurrentIndex(index)
        self._size_combo.setFixedWidth(80)
        self._size_combo.currentIndexChanged.connect(self._on_size_changed)
        layout.addWidget(self._size_combo)

        self._btn_first.clicked.connect(lambda: self.page_changed.emit(1))
        self._btn_prev.clicked.connect(
            lambda: self.page_changed.emit(max(1, self._page - 1))
        )
        self._btn_next.clicked.connect(
            lambda: self.page_changed.emit(self._page + 1)
        )
        self._btn_last.clicked.connect(
            lambda: self.page_changed.emit(self.page_count())
        )

        self._btn_first.installEventFilter(self)
        self.update_state(0, 1, self._page_size)

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _nav_button(text: str, tooltip: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("iconButton")
        button.setFixedSize(32, 32)
        button.setToolTip(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _on_size_changed(self, index: int) -> None:
        size = int(self._size_combo.itemData(index))
        if size and size != self._page_size:
            self.page_size_changed.emit(size)

    def page_count(self) -> int:
        if self._total <= 0:
            return 1
        return (self._total + self._page_size - 1) // self._page_size

    # ------------------------------------------------------------ estado

    def update_state(self, total: int, page: int, page_size: int) -> None:
        """Atualiza todos os rótulos e o estado dos botões."""
        self._total = max(0, total)
        self._page_size = max(1, page_size)
        pages = self.page_count()
        self._page = min(max(1, page), pages)

        self._page_label.setText(f"Página {self._page} de {pages}")

        if self._total == 0:
            self._summary_label.setText("Nenhum resultado")
        else:
            start = (self._page - 1) * self._page_size + 1
            end = min(self._total, self._page * self._page_size)
            self._summary_label.setText(
                f"Mostrando {start:,}–{end:,} de {self._total:,}"
                .replace(",", ".")
            )

        self._btn_first.setEnabled(self._page > 1)
        self._btn_prev.setEnabled(self._page > 1)
        self._btn_next.setEnabled(self._page < pages)
        self._btn_last.setEnabled(self._page < pages)

        index = self._size_combo.findData(self._page_size)
        if index >= 0 and self._size_combo.currentIndex() != index:
            self._size_combo.blockSignals(True)
            self._size_combo.setCurrentIndex(index)
            self._size_combo.blockSignals(False)

    def current_page(self) -> int:
        return self._page

    def current_page_size(self) -> int:
        return self._page_size
