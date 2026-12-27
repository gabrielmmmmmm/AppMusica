"""Widgets de gráficos pintados manualmente (dashboard).

- ``BarChart`` — barras horizontais (gêneros, artistas, formatos);
- ``DonutChart`` — rosca com legenda (CDs vs HDs, por exemplo).

Ambos são conscientes do tema (repintam ao mudar), animam discretamente
a entrada dos dados e não dependem de bibliotecas externas.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from .. import theme

EMPTY_TEXT = "Sem dados para exibir"


class _AnimatedWidget(QWidget):
    """Base com animação de entrada (0 → 1) e repinta ao trocar de tema."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._progress: float = 1.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(450)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._on_progress)

    def _on_progress(self, value) -> None:
        self._progress = float(value)
        self.update()

    def restart_animation(self) -> None:
        self._progress = 0.0
        self._animation.stop()
        self._animation.start()

    def theme_changed(self) -> None:
        self.update()


class BarChart(_AnimatedWidget):
    """Gráfico de barras horizontais com rótulo à esquerda."""

    BAR_HEIGHT = 22
    BAR_GAP = 12

    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._data: list[tuple[str, int]] = []
        self.setMinimumHeight(80)

    def set_data(self, data: list[tuple[str, int]]) -> None:
        new_data = list(data)
        if new_data == self._data:
            # mesmo dado (ex.: troca de tema) — apenas repinta, sem animação
            self.update()
            return
        self._data = new_data
        self.updateGeometry()
        self.restart_animation()
        self.update()

    def data(self) -> list[tuple[str, int]]:
        return list(self._data)

    def sizeHint(self):  # noqa: N802 (API Qt)
        from PySide6.QtCore import QSize

        if not self._data:
            return QSize(320, 100)
        return QSize(420, len(self._data) * (self.BAR_HEIGHT + self.BAR_GAP) + 16)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not self._data:
            painter.setPen(QColor(theme.color("text_faint")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, EMPTY_TEXT)
            painter.end()
            return

        font = QFont(self.font())
        font.setPointSizeF(9.5)
        painter.setFont(font)
        metrics = QFontMetricsF(font)

        label_width = min(
            170.0, max(metrics.horizontalAdvance(name) for name, _ in self._data) + 14
        )
        value_width = max(
            metrics.horizontalAdvance(f"{value:,}".replace(",", ".")) + 18
            for _, value in self._data
        )
        value_width = max(value_width, 44.0)

        rect = self.rect().adjusted(2, 6, -2, -6)
        total = max(1, max(value for _, value in self._data))
        n = len(self._data)
        available_h = rect.height() - (n - 1) * self.BAR_GAP
        bar_h = min(float(self.BAR_HEIGHT), available_h / n)
        step = bar_h + self.BAR_GAP

        for index, (name, value) in enumerate(self._data):
            y = rect.top() + index * step
            bar_rect = QRectF(
                rect.left() + label_width,
                y,
                max(4.0, (rect.width() - label_width - value_width)) * (value / total)
                * self._progress,
                bar_h,
            )

            # rótulo
            painter.setPen(QColor(theme.color("text_muted")))
            name_rect = QRectF(rect.left(), y - 2, label_width - 10, bar_h + 4)
            elided = metrics.elidedText(
                name, Qt.TextElideMode.ElideRight, int(name_rect.width())
            )
            painter.drawText(
                name_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided,
            )

            # barra
            color = QColor(theme.CHART_SERIES[index % len(theme.CHART_SERIES)])
            path = QPainterPath()
            path.addRoundedRect(bar_rect, bar_h / 2, bar_h / 2)
            painter.fillPath(path, QBrush(color))

            # valor
            painter.setPen(QColor(theme.color("text_strong")))
            value_rect = QRectF(
                bar_rect.right() + 8, y - 2, value_width, bar_h + 4
            )
            painter.drawText(
                value_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{value:,}".replace(",", "."),
            )

        painter.end()


class DonutChart(_AnimatedWidget):
    """Gráfico de rosca com legenda à direita."""

    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._data: list[tuple[str, int]] = []
        self.setMinimumHeight(150)

    def set_data(self, data: list[tuple[str, int]]) -> None:
        new_data = list(data)
        if new_data == self._data:
            self.update()
            return
        self._data = new_data
        self.updateGeometry()
        self.restart_animation()
        self.update()

    def sizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize

        return QSize(440, max(160, len(self._data) * 24 + 24))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not self._data or sum(v for _, v in self._data) == 0:
            painter.setPen(QColor(theme.color("text_faint")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, EMPTY_TEXT)
            painter.end()
            return

        total = sum(value for _, value in self._data)
        rect = self.rect().adjusted(6, 6, -6, -6)
        donut_side = min(rect.height(), rect.width() * 0.5)
        donut_rect = QRectF(
            rect.left(),
            rect.top() + (rect.height() - donut_side) / 2,
            donut_side,
            donut_side,
        )

        # anel de fundo
        pen = QPen(QColor(theme.color("border")))
        pen.setWidthF(max(14.0, donut_side * 0.16))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawArc(donut_rect, 0, 360 * 16)

        # fatias
        start_angle = 90 * 16  # começa no topo (anti-horário padrão do Qt)
        for index, (name, value) in enumerate(self._data):
            span = -int(360 * 16 * (value / total))  # sentido horário
            color = QColor(theme.CHART_SERIES[index % len(theme.CHART_SERIES)])
            pen = QPen(color)
            pen.setWidthF(max(14.0, donut_side * 0.16))
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(pen)
            painter.drawArc(donut_rect, start_angle, span)
            start_angle += span

        # centro
        painter.setPen(QColor(theme.color("text_strong")))
        center_font = QFont(self.font())
        center_font.setPointSizeF(max(12.0, donut_side * 0.13))
        center_font.setBold(True)
        painter.setFont(center_font)
        painter.drawText(
            donut_rect, Qt.AlignmentFlag.AlignCenter, f"{total:,}".replace(",", ".")
        )

        # legenda
        legend_font = QFont(self.font())
        legend_font.setPointSizeF(9.5)
        painter.setFont(legend_font)
        metrics = QFontMetricsF(legend_font)
        legend_x = donut_rect.right() + 18
        legend_width = max(0, rect.right() - legend_x)
        line_h = 24.0
        legend_top = rect.top() + max(0.0, (rect.height() - len(self._data) * line_h) / 2)

        for index, (name, value) in enumerate(self._data):
            y = legend_top + index * line_h
            color = QColor(theme.CHART_SERIES[index % len(theme.CHART_SERIES)])
            swatch = QRectF(legend_x, y + 4, 12, 12)
            path = QPainterPath()
            path.addRoundedRect(swatch, 3, 3)
            painter.fillPath(path, QBrush(color))

            pct = round(100 * value / total)
            text = f"{name}  ·  {value:,} ({pct}%)".replace(",", ".")
            painter.setPen(QColor(theme.color("text_muted")))
            text_rect = QRectF(legend_x + 20, y, legend_width - 20, line_h)
            elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                        int(text_rect.width()))
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided,
            )

        painter.end()
