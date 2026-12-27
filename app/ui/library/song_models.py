"""Modelos de exibição da biblioteca.

- ``SongTableModel`` — modelo de tabela (colunas configuráveis);
- ``SongVisualModel`` — modelo de lista/cards (uma linha por música);
- ``SongItemDelegate`` — pintura de lista (linha dupla) e de card
  (capa + título + artista), consciente do tema e de telas HiDPI.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QAbstractListModel,
    QAbstractTableModel,
    QModelIndex,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ...repositories.song_repository import SongRow
from ...utils.formatters import format_duration
from .. import icons, theme
from ..components.cover import cover_pixmap

# (chave, cabeçalho, largura padrão, alinhamento à direita)
COLUMNS: list[tuple[str, str, int, bool]] = [
    ("favorite", "Fav.", 40, False),
    ("title", "Título", 260, False),
    ("artist", "Artista", 190, False),
    ("album", "Álbum", 210, False),
    ("genre", "Gênero", 120, False),
    ("year", "Ano", 70, True),
    ("track", "Faixa", 64, True),
    ("duration", "Duração", 84, True),
    ("format", "Formato", 84, False),
    ("bitrate", "Bitrate", 86, True),
    ("media_type", "Mídia", 96, False),
    ("location", "Localização", 180, False),
    ("cd", "CD", 110, False),
    ("composer", "Compositor", 180, False),
    ("notes", "Observações", 200, False),
]

COLUMN_KEYS = [col[0] for col in COLUMNS]

_ATTR = {
    "title": "title", "artist": "artist_name", "album": "album_title",
    "genre": "genre_name", "year": "year", "track": "track_number",
    "format": "format", "bitrate": "bitrate", "composer": "composer",
    "notes": "notes",
}


def _text(row: SongRow, key: str) -> str:
    """Valor textual de uma coluna (com rótulos amigáveis)."""
    if key == "favorite":
        return "★" if row.favorite else ""
    if key == "duration":
        return format_duration(row.duration_seconds)
    if key == "media_type":
        return "CD / física" if row.media_type == "PHYSICAL" else "HD / digital"
    if key == "location":
        return row.physical_location or row.hard_drive_name or "—"
    if key == "cd":
        return row.cd_identifier or "—"
    value = getattr(row, _ATTR[key], None)
    if value is None or value == "":
        return "—"
    return f"{value} kbps" if key == "bitrate" else str(value)


def _draw_cover(painter: QPainter, x: float, y: float, side: float,
                cover_path: str | None, radius: float = 8.0) -> None:
    """Desenha a capa (ou placeholder) em um quadrado, corretamente em HiDPI."""
    pm = cover_pixmap(cover_path, int(side))
    if pm.isNull():
        return
    dpr = pm.devicePixelRatio()
    logical = pm.width() / dpr if dpr else pm.width()
    painter.save()
    painter.setClipRect(QRectF(x, y, side, side))
    painter.drawPixmap(int(x), int(y), int(logical), int(logical), pm)
    painter.restore()


class SongTableModel(QAbstractTableModel):
    """Modelo de tabela da biblioteca.

    Todas as colunas de ``COLUMNS`` existem no modelo; a página oculta as
    indesejadas via ``QTableView.hideColumn`` (a lógica de visibilidade fica
    no modelo para persistir a configuração).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[SongRow] = []
        self._hidden: set[str] = set()

    # ------------------------------------------------------------ dados

    def set_rows(self, rows: list[SongRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rows(self) -> list[SongRow]:
        return self._rows

    def row_at(self, index: QModelIndex) -> SongRow | None:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()]

    def song_id_at(self, index: QModelIndex) -> int | None:
        row = self.row_at(index)
        return row.id if row else None

    def selected_ids(self, indexes: list[QModelIndex]) -> list[int]:
        ids: list[int] = []
        for index in indexes:
            song_id = self.song_id_at(index)
            if song_id is not None and song_id not in ids:
                ids.append(song_id)
        return ids

    # ------------------------------------------------------------ colunas

    def is_hidden(self, key: str) -> bool:
        return key in self._hidden

    def set_hidden(self, key: str, hidden: bool) -> None:
        if hidden:
            self._hidden.add(key)
        else:
            self._hidden.discard(key)

    def hidden_keys(self) -> set[str]:
        return set(self._hidden)

    def apply_visibility(self, view) -> None:
        """Sincroniza colunas ocultas com a visão."""
        for logical, (key, *_rest) in enumerate(COLUMNS):
            if key in self._hidden:
                view.hideColumn(logical)
            else:
                view.showColumn(logical)

    # ------------------------------------------------------------ API Qt

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.row_at(index)
        if row is None or not (0 <= index.column() < len(COLUMNS)):
            return None
        key = COLUMN_KEYS[index.column()]

        if role == Qt.ItemDataRole.DisplayRole:
            return _text(row, key)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            right = COLUMNS[index.column()][3]
            if right:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.UserRole:
            return row

        if role == Qt.ItemDataRole.DecorationRole and key == "favorite":
            color = theme.color("amber") if row.favorite else theme.color("border_strong")
            return icons.icon("star", color, 15)

        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [row.title, row.artist_name]
            if row.album_title:
                parts.append(row.album_title)
            if row.year:
                parts.append(str(row.year))
            if row.composer:
                parts.append(f"Compositor: {row.composer}")
            if row.notes:
                parts.append(f"Obs.: {row.notes}")
            return " · ".join(parts)

        if role == Qt.ItemDataRole.FontRole and key == "title":
            font = QFont()
            font.setBold(True)
            return font

        return None

    def headerData(self, section: int, orientation: Qt.Orientation,  # noqa: N802
                   role: int = Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not (0 <= section < len(COLUMNS)):
            return None
        key, header, _width, _right = COLUMNS[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return header
        if role == Qt.ItemDataRole.ToolTipRole:
            return {
                "favorite": "Favoritos",
                "media_type": "Tipo de mídia (CD / HD)",
                "location": "Localização física ou HD",
                "cd": "CD de origem",
            }.get(key, header)
        if role == Qt.ItemDataRole.SizeHintRole:
            from PySide6.QtCore import QSize as _QSize

            return _QSize(COLUMNS[section][2], 34)
        return None


class SongVisualModel(QAbstractListModel):
    """Modelo para visualização em lista compacta e em cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[SongRow] = []

    def set_rows(self, rows: list[SongRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rows(self) -> list[SongRow]:
        return self._rows

    def row_at(self, index: QModelIndex) -> SongRow | None:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()]

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index)
        if row is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return row.title
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [row.artist_name]
            if row.album_title:
                parts.append(row.album_title)
            if row.year:
                parts.append(str(row.year))
            text = " · ".join(parts)
            return ("★ " + text) if row.favorite else text
        return None


class SongItemDelegate(QStyledItemDelegate):
    """Pintura personalizada: cards (capa + textos) e lista compacta."""

    def __init__(self, mode: str = "cards", parent=None):
        super().__init__(parent)
        self.mode = mode  # "cards" | "list"

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        if self.mode == "cards":
            return QSize(178, 236)
        return QSize(260, 54)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,  # noqa: N802
              index: QModelIndex) -> None:
        row: SongRow | None = index.data(Qt.ItemDataRole.UserRole)
        if row is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.color("accent_soft")))
            painter.drawRoundedRect(option.rect.adjusted(2, 2, -2, -2), 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.color("card_hover")))
            painter.drawRoundedRect(option.rect.adjusted(2, 2, -2, -2), 8, 8)

        if self.mode == "cards":
            self._paint_card(painter, option, row)
        else:
            self._paint_list(painter, option, row)
        painter.restore()

    # ------------------------------------------------------------ cards

    def _paint_card(self, painter: QPainter, option: QStyleOptionViewItem,
                    row: SongRow) -> None:
        rect = option.rect.adjusted(8, 8, -8, -8)
        side = float(rect.width())

        _draw_cover(painter, rect.left(), rect.top(), side, row.cover_path)

        if row.favorite:
            star_size = 26.0
            star_rect = QRectF(
                rect.right() - star_size - 6, rect.top() + 6, star_size, star_size
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawRoundedRect(star_rect, 7, 7)
            star = icons.pixmap("star", "#f0b429", 15)
            if not star.isNull():
                painter.drawPixmap(
                    int(star_rect.center().x() - 7), int(star_rect.center().y() - 7), star
                )

        text_top = rect.top() + side + 8
        title_rect = QRectF(rect.left(), text_top, rect.width(), 18)
        subtitle_rect = QRectF(rect.left(), text_top + 19, rect.width(), 16)

        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSizeF(9.5)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.color("text_strong")))
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, row.title, title_rect.width()),
        )

        subtitle = row.artist_name
        if row.year:
            subtitle = f"{subtitle} · {row.year}"
        sub_font = QFont()
        sub_font.setPointSizeF(8.5)
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.color("text_muted")))
        painter.drawText(
            subtitle_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, subtitle, subtitle_rect.width()),
        )

    # ------------------------------------------------------------ lista

    def _paint_list(self, painter: QPainter, option: QStyleOptionViewItem,
                    row: SongRow) -> None:
        rect = option.rect.adjusted(10, 5, -10, -5)
        side = float(rect.height())

        _draw_cover(painter, rect.left(), rect.top(), side, row.cover_path)

        text_left = rect.left() + side + 12
        width = rect.right() - text_left
        title_rect = QRectF(text_left, rect.top() + 1, width, 20)
        subtitle_rect = QRectF(text_left, rect.top() + 22, width, 18)

        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSizeF(10)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.color("text_strong")))
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, row.title, title_rect.width()),
        )

        parts = [row.artist_name]
        if row.album_title:
            parts.append(row.album_title)
        if row.year:
            parts.append(str(row.year))
        if row.media_type == "PHYSICAL" and row.cd_identifier:
            parts.append(f"CD {row.cd_identifier}")

        sub_font = QFont()
        sub_font.setPointSizeF(8.5)
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.color("text_muted")))
        painter.drawText(
            subtitle_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, " · ".join(parts), subtitle_rect.width()),
        )

        if row.favorite:
            star = icons.pixmap("star", "#f0b429", 13)
            if not star.isNull():
                painter.drawPixmap(int(rect.right() - 13),
                                   int(rect.center().y()) - 6, star)


def _elide(painter: QPainter, text: str, width: float) -> str:
    return QFontMetricsF(painter.font()).elidedText(
        text, Qt.TextElideMode.ElideRight, max(0, int(width))
    )
