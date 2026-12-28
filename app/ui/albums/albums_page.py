"""Página de álbuns: grade de capas + vista de detalhe com faixas.

- grade com capa/título/artista/contagens + busca instantânea;
- detalhe: metadados, descrição, faixas do álbum e ações
  (editar, favoritar, ver músicas, excluir — as músicas NÃO são excluídas);
- ``open_album(id)`` é a porta de entrada usada por outras páginas.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QStyle,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...database.connection import session_scope
from ...database.models import Album, Song
from ...repositories.catalog_repository import AlbumCard, CatalogRepository
from ...repositories.song_repository import SongFilters, SongRepository
from ...services.music_service import MusicService, ValidationError
from ...utils.formatters import format_duration
from .. import icons, theme
from ..components.cover import cover_pixmap
from ..library.song_models import _draw_cover

logger = logging.getLogger(__name__)

GRID_ITEM_SIZE = QSize(190, 268)
COVER_SIDE = 174


class AlbumCardDelegate(QStyledItemDelegate):
    """Pintura do card de álbum (capa + título + artista + contagem)."""

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return GRID_ITEM_SIZE

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,  # noqa: N802
              index) -> None:
        card: AlbumCard | None = index.data(Qt.ItemDataRole.UserRole)
        if card is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.color("accent_soft")))
            painter.drawRoundedRect(option.rect.adjusted(2, 2, -2, -2), 10, 10)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.color("card_hover")))
            painter.drawRoundedRect(option.rect.adjusted(2, 2, -2, -2), 10, 10)

        rect = option.rect.adjusted(8, 8, -8, -8)
        side = float(min(rect.width(), COVER_SIDE))
        cover_x = rect.left() + (rect.width() - side) / 2
        _draw_cover(painter, cover_x, rect.top(), side, card.cover_path)

        if card.favorite:
            star_size = 26.0
            star_rect = QRectF(
                cover_x + side - star_size - 6, rect.top() + 6,
                star_size, star_size,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawRoundedRect(star_rect, 7, 7)
            star = icons.pixmap("star", "#f0b429", 15)
            if not star.isNull():
                painter.drawPixmap(
                    int(star_rect.center().x() - 7),
                    int(star_rect.center().y() - 7), star,
                )

        text_top = rect.top() + side + 8
        title_rect = QRectF(rect.left(), text_top, rect.width(), 18)
        artist_rect = QRectF(rect.left(), text_top + 19, rect.width(), 16)
        count_rect = QRectF(rect.left(), text_top + 36, rect.width(), 15)

        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSizeF(9.5)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.color("text_strong")))
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, card.title, title_rect.width()),
        )

        sub_font = QFont()
        sub_font.setPointSizeF(8.5)
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.color("text_muted")))
        artist_text = card.artist_name
        if card.release_year:
            artist_text = f"{artist_text} · {card.release_year}"
        painter.drawText(
            artist_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, artist_text, artist_rect.width()),
        )
        painter.setPen(QColor(theme.color("text_faint")))
        painter.drawText(
            count_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            f"{card.song_count} faixa(s)",
        )
        painter.restore()


def _elide(painter: QPainter, text: str, width: float) -> str:
    from PySide6.QtGui import QFontMetricsF

    return QFontMetricsF(painter.font()).elidedText(
        text, Qt.TextElideMode.ElideRight, max(0, int(width))
    )


class _AlbumListModel(QAbstractListModel):
    """Modelo leve da grade de álbuns."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: list[AlbumCard] = []

    def set_cards(self, cards: list[AlbumCard]) -> None:
        self.beginResetModel()
        self._cards = list(cards)
        self.endResetModel()

    def card_at(self, index) -> AlbumCard | None:
        if not index.isValid() or not (0 <= index.row() < len(self._cards)):
            return None
        return self._cards[index.row()]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._cards)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        card = self.card_at(index)
        if card is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return card.title
        if role == Qt.ItemDataRole.UserRole:
            return card
        if role == Qt.ItemDataRole.ToolTipRole:
            return (
                f"{card.title} — {card.artist_name}"
                + (f" ({card.release_year})" if card.release_year else "")
                + f" · {card.song_count} faixa(s)"
            )
        return None


class AlbumsPage(QWidget):
    """Página de álbuns (grade ↔ detalhe)."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._text = ""
        self._current_album_id: int | None = None
        self._cards: list[AlbumCard] = []
        self._loading = False

        self._build_ui()

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(280)
        self._search_timer.timeout.connect(self._apply_search)
        self._search_edit.textChanged.connect(lambda _t: self._search_timer.start())

        window.data_changed.connect(self._on_data_changed)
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
        title = QLabel("Álbuns")
        title.setObjectName("pageTitle")
        self._subtitle = QLabel("Todos os álbuns da coleção")
        self._subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(self._subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        self._new_button = QPushButton("Novo álbum")
        self._new_button.setObjectName("primary")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self.open_new_album_dialog)
        header.addWidget(self._new_button)
        root.addLayout(header)

        search_frame = QFrame()
        search_frame.setObjectName("card")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(14, 0, 8, 0)
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("searchInput")
        self._search_edit.setPlaceholderText(
            "Buscar álbum por título, artista, gênero ou gravadora…"
        )
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedHeight(38)
        search_layout.addWidget(self._search_edit)
        root.addWidget(search_frame)

        self._stack = QStackedWidget()

        self._empty = QLabel()
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._stack.addWidget(self._empty)

        self._grid = QListView()
        self._grid.setViewMode(QListView.ViewMode.IconMode)
        self._grid.setMovement(QListView.Movement.Static)
        self._grid.setResizeMode(QListView.ResizeMode.Adjust)
        self._grid.setWrapping(True)
        self._grid.setSpacing(14)
        self._grid.setGridSize(QSize(214, 296))
        self._grid.setIconSize(QSize(160, 160))
        self._grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._grid.setMouseTracking(True)
        self._model = _AlbumListModel(self)
        self._grid.setModel(self._model)
        self._grid.setItemDelegate(AlbumCardDelegate(self._grid))
        self._grid.doubleClicked.connect(self._on_double_clicked)
        self._grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._grid.customContextMenuRequested.connect(self._show_context_menu)
        self._stack.addWidget(self._grid)

        self._detail = self._build_detail()
        self._stack.addWidget(self._detail)

        root.addWidget(self._stack, 1)

    def _build_detail(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        back_row = QHBoxLayout()
        self._back_button = QPushButton("← Voltar")
        self._back_button.setObjectName("ghost")
        self._back_button.clicked.connect(self._back_to_grid)
        back_row.addWidget(self._back_button)
        back_row.addStretch(1)
        layout.addLayout(back_row)

        top = QHBoxLayout()
        top.setSpacing(20)

        self._detail_cover = QLabel()
        self._detail_cover.setFixedSize(180, 180)
        self._detail_cover.setScaledContents(True)
        top.addWidget(self._detail_cover)

        info = QVBoxLayout()
        info.setSpacing(6)
        self._detail_title = QLabel("—")
        self._detail_title.setObjectName("pageTitle")
        self._detail_meta = QLabel("")
        self._detail_meta.setObjectName("pageSubtitle")
        info.addWidget(self._detail_title)
        info.addWidget(self._detail_meta)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._btn_enrich = QPushButton("Buscar online")
        self._btn_enrich.setIcon(icons.icon("globe", theme.color("text_muted"), 15))
        self._btn_enrich.setToolTip(
            "Consultar MusicBrainz/Cover Art Archive (nada é gravado sem "
            "autorização)"
        )
        self._btn_enrich.clicked.connect(self._enrich_current)
        self._btn_edit = QPushButton("Editar")
        self._btn_edit.setIcon(icons.icon("edit", theme.color("text_muted"), 15))
        self._btn_edit.clicked.connect(self._edit_current)
        self._btn_favorite = QPushButton("Favoritar")
        self._btn_favorite.setIcon(icons.icon("star", theme.color("amber"), 15))
        self._btn_favorite.clicked.connect(self._toggle_favorite)
        self._btn_songs = QPushButton("Ver músicas")
        self._btn_songs.setIcon(icons.icon("music", theme.color("text_muted"), 15))
        self._btn_songs.clicked.connect(self._view_songs)
        self._btn_delete = QPushButton("Excluir")
        self._btn_delete.setObjectName("danger")
        self._btn_delete.setIcon(icons.icon("trash", theme.color("red"), 15))
        self._btn_delete.clicked.connect(self._delete_current)
        for button in (self._btn_enrich, self._btn_edit, self._btn_favorite,
                       self._btn_songs, self._btn_delete):
            actions.addWidget(button)
        actions.addStretch(1)
        info.addLayout(actions)
        info.addStretch(1)
        top.addLayout(info, 1)
        layout.addLayout(top)

        desc_label = QLabel("Descrição")
        desc_label.setObjectName("sectionTitle")
        layout.addWidget(desc_label)
        self._detail_description = QPlainTextEdit()
        self._detail_description.setReadOnly(True)
        self._detail_description.setPlaceholderText("Sem descrição.")
        self._detail_description.setFixedHeight(80)
        layout.addWidget(self._detail_description)

        tracks_label = QLabel("Faixas")
        tracks_label.setObjectName("sectionTitle")
        layout.addWidget(tracks_label)
        self._detail_tracks = QListWidget()
        self._detail_tracks.setObjectName("compactList")
        self._detail_tracks.setMinimumHeight(180)
        layout.addWidget(self._detail_tracks, 1)

        return widget

    # ------------------------------------------------------------ dados

    def refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        try:
            showing_detail = (
                self._current_album_id is not None
                and self._stack.currentWidget() is self._detail
            )
            if showing_detail:
                self._populate_detail(self._current_album_id)
                return

            with session_scope() as session:
                self._cards = CatalogRepository(session).album_cards(self._text)
            self._model.set_cards(self._cards)

            total = len(self._cards)
            count = f"{total:,}".replace(",", ".")
            if self._text:
                self._subtitle.setText(f"{count} álbum(ns) para a busca atual")
            else:
                self._subtitle.setText(f"{count} álbum(ns) na coleção")

            if total == 0:
                if self._text:
                    self._empty.setText("Nenhum álbum encontrado para a busca.")
                else:
                    self._empty.setText(
                        "Nenhum álbum cadastrado ainda.\n"
                        "Cadastre um álbum ou importe músicas para começar."
                    )
                self._stack.setCurrentWidget(self._empty)
            else:
                self._stack.setCurrentWidget(self._grid)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar álbuns")
            self._window.show_message("Erro ao carregar álbuns", 4000)
        finally:
            self._loading = False

    def _apply_search(self) -> None:
        text = self._search_edit.text()
        if text == self._text:
            return
        self._text = text
        if self._current_album_id is not None:
            self._back_to_grid()
        else:
            self.refresh()

    def _on_double_clicked(self, index) -> None:
        card = self._model.card_at(index)
        if card is not None:
            self.open_album(card.id)

    def open_album(self, album_id: int) -> None:
        """Abre a vista de detalhe do álbum (usado por outras páginas)."""
        self._current_album_id = album_id
        self._populate_detail(album_id)
        self._stack.setCurrentWidget(self._detail)

    def _back_to_grid(self) -> None:
        self._current_album_id = None
        self.refresh()

    def _populate_detail(self, album_id: int) -> None:
        try:
            with session_scope() as session:
                album = session.get(Album, album_id)
                if album is None:
                    self._back_to_grid()
                    return
                artist_name = album.artist.name if album.artist else "—"
                genre_name = album.genre.name if album.genre else None
                cd_text = album.cd.identifier if album.cd else None
                title = album.title
                year = album.release_year
                label = album.label
                description = album.description or ""
                favorite = bool(album.favorite)
                cover_path = album.cover_path

                filters = SongFilters(
                    album_id=album_id, sort_field="track", limit=300
                )
                tracks = SongRepository(session).page(filters)

            self._current_album_id = album_id
            self._detail_title.setText(title)
            meta_parts = [artist_name]
            if year:
                meta_parts.append(str(year))
            if genre_name:
                meta_parts.append(genre_name)
            if label:
                meta_parts.append(label)
            if cd_text:
                meta_parts.append(f"CD {cd_text}")
            meta_parts.append(f"{len(tracks)} faixa(s)")
            self._detail_meta.setText(" · ".join(meta_parts))
            self._detail_description.setPlainText(description)
            self._btn_favorite.setText(
                "Remover favorito" if favorite else "Favoritar"
            )
            self._detail_cover.setPixmap(cover_pixmap(cover_path, 180))

            self._detail_tracks.clear()
            for track in tracks:
                number = f"{track.track_number}. " if track.track_number else ""
                duration = format_duration(track.duration_seconds)
                item = QListWidgetItem(
                    f"{number}{track.title}  ·  {duration}"
                )
                item.setData(Qt.ItemDataRole.UserRole, track.id)
                self._detail_tracks.addItem(item)
            if not tracks:
                self._detail_tracks.addItem(
                    QListWidgetItem(
                        "Nenhuma música vinculada a este álbum."
                    )
                )
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar detalhe do álbum")
            self._window.show_message("Erro ao carregar o álbum", 4000)

    # ------------------------------------------------------------ ações

    def open_new_album_dialog(self) -> None:
        from ..dialogs.album_dialog import AlbumDialog

        dialog = AlbumDialog(self._window, album_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("albums")

    def _edit_current(self) -> None:
        if self._current_album_id is None:
            return
        self._edit_id(self._current_album_id)

    def _enrich_current(self) -> None:
        """Consulta online e aplica só o que o usuário autorizar."""
        if self._current_album_id is None:
            return
        from ..dialogs.enrich_dialog import run_enrichment

        applied = run_enrichment(
            self._window, "album", self._current_album_id, parent=self
        )
        if applied:
            self._populate_detail(self._current_album_id)

    def _toggle_favorite(self) -> None:
        if self._current_album_id is None:
            return
        with session_scope() as session:
            album = session.get(Album, self._current_album_id)
            favorite = not bool(album.favorite) if album else False
        MusicService().set_album_favorite(self._current_album_id, favorite)
        self._window.show_message(
            "Álbum favoritado" if favorite else "Álbum removido dos favoritos"
        )
        self._populate_detail(self._current_album_id)
        self._window.notify_data_changed("albums")

    def _view_songs(self) -> None:
        if self._current_album_id is None:
            return
        self._songs_of(self._current_album_id)

    def _delete_current(self) -> None:
        if self._current_album_id is None:
            return
        if self._delete_id_core(self._current_album_id):
            self._back_to_grid()
            self._window.notify_data_changed("albums")

    # ações usadas também pelo menu de contexto
    def _edit_id(self, album_id: int) -> None:
        from ..dialogs.album_dialog import AlbumDialog

        dialog = AlbumDialog(self._window, album_id=album_id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("albums")

    def _favorite_id(self, album_id: int) -> None:
        with session_scope() as session:
            album = session.get(Album, album_id)
            favorite = not bool(album.favorite) if album else False
        MusicService().set_album_favorite(album_id, favorite)
        self._window.show_message(
            "Álbum favoritado" if favorite else "Álbum removido dos favoritos"
        )
        self._window.notify_data_changed("albums")

    def _songs_of(self, album_id: int) -> None:
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(album_id=album_id, text="")

    def _delete_id_core(self, album_id: int) -> bool:
        """Confirma e exclui o álbum; as músicas são mantidas."""
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.warning(
            self,
            "Excluir álbum",
            "Excluir este álbum da coleção?\n\n"
            "As músicas vinculadas NÃO serão excluídas — apenas o vínculo "
            "com o álbum será desligado.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            unlinked = MusicService().delete_album(album_id)
            self._window.show_message(
                f"Álbum excluído ({unlinked} música(s) mantidas)"
            )
            return True
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao excluir álbum")
            self._window.show_message("Erro ao excluir o álbum", 4000)
            return False

    def _delete_id(self, album_id: int) -> None:
        if self._delete_id_core(album_id):
            if (
                self._stack.currentWidget() is self._detail
                and self._current_album_id == album_id
            ):
                self._back_to_grid()
            self._window.notify_data_changed("albums")

    # ------------------------------------------------------------ interações

    def _show_context_menu(self, pos) -> None:
        index = self._grid.indexAt(pos)
        if not index.isValid():
            return
        if not self._grid.selectionModel().isSelected(index):
            self._grid.setCurrentIndex(index)
        card = self._model.card_at(index)
        if card is None:
            return

        menu = QMenu(self)

        def add(label: str, icon_name: str, slot) -> QAction:
            action = QAction(
                icons.icon(icon_name, theme.color("text_muted"), 15), label, menu
            )
            action.triggered.connect(slot)
            menu.addAction(action)
            return action

        add("Ver detalhe", "external", lambda: self.open_album(card.id))
        add("Editar…", "edit", lambda: self._edit_id(card.id))
        add(
            "Remover dos favoritos" if card.favorite else "Favoritar",
            "star",
            lambda: self._favorite_id(card.id),
        )
        add("Ver músicas", "music", lambda: self._songs_of(card.id))
        menu.addSeparator()
        add("Excluir…", "trash", lambda: self._delete_id(card.id))
        menu.exec(self._grid.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ API

    def focus_search(self) -> None:
        self._search_edit.setFocus()
        self._search_edit.selectAll()

    def on_activated(self) -> None:
        self.refresh()

    def _on_data_changed(self, _entity: str) -> None:
        pass  # a janela já chama refresh() na página ativa

    def _on_theme_changed(self) -> None:
        muted = theme.color("text_muted")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._btn_enrich.setIcon(icons.icon("globe", muted, 15))
        self._btn_edit.setIcon(icons.icon("edit", muted, 15))
        self._btn_songs.setIcon(icons.icon("music", muted, 15))
        self._btn_delete.setIcon(icons.icon("trash", theme.color("red"), 15))
        self._grid.viewport().update()
        self._detail_tracks.viewport().update()
