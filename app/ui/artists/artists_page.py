"""Página de artistas: grade de cards + vista de detalhe.

- grade com foto/nome/contagens + busca instantânea (debounce);
- detalhe: biografia, metadados, álbuns do artista e ações
  (editar, favoritar, ver músicas, excluir com confirmação);
- exclusão respeita o vínculo RESTRICT do banco (mensagem amigável).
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
    QVBoxLayout,
    QWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QPlainTextEdit,
)

from ...database.connection import session_scope
from ...database.models import Artist
from ...repositories.catalog_repository import ArtistCard, CatalogRepository
from ...services.music_service import MusicService, ValidationError
from .. import icons, theme
from ..components.cover import cover_pixmap
from ..library.song_models import _draw_cover

logger = logging.getLogger(__name__)

GRID_ITEM_SIZE = QSize(190, 246)
PHOTO_SIDE = 174


class ArtistCardDelegate(QStyledItemDelegate):
    """Pintura do card de artista (foto + nome + contagens)."""

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return GRID_ITEM_SIZE

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,  # noqa: N802
              index) -> None:
        card: ArtistCard | None = index.data(Qt.ItemDataRole.UserRole)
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
        side = float(min(rect.width(), PHOTO_SIDE))
        photo_x = rect.left() + (rect.width() - side) / 2
        _draw_cover(painter, photo_x, rect.top(), side, card.photo_path)

        if card.favorite:
            star_size = 26.0
            star_rect = QRectF(
                photo_x + side - star_size - 6, rect.top() + 6,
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
        name_rect = QRectF(rect.left(), text_top, rect.width(), 20)
        counts_rect = QRectF(rect.left(), text_top + 21, rect.width(), 16)

        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSizeF(10.5)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.color("text_strong")))
        painter.drawText(
            name_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            _elide(painter, card.name, name_rect.width()),
        )

        sub_font = QFont()
        sub_font.setPointSizeF(8.5)
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.color("text_muted")))
        counts = f"{card.song_count} música(s) · {card.album_count} álbum(ns)"
        painter.drawText(
            counts_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextSingleLine),
            counts,
        )
        painter.restore()


def _elide(painter: QPainter, text: str, width: float) -> str:
    from PySide6.QtGui import QFontMetricsF

    return QFontMetricsF(painter.font()).elidedText(
        text, Qt.TextElideMode.ElideRight, max(0, int(width))
    )


class ArtistsPage(QWidget):
    """Página de artistas (grade ↔ detalhe)."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._text = ""
        self._current_artist_id: int | None = None
        self._cards: list[ArtistCard] = []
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

        # --- cabeçalho ---
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Artistas")
        title.setObjectName("pageTitle")
        self._subtitle = QLabel("Todos os artistas da coleção")
        self._subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(self._subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        self._new_button = QPushButton("Novo artista")
        self._new_button.setObjectName("primary")
        self._new_button.setIcon(icons.icon("plus", "#ffffff", 16))
        self._new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_button.clicked.connect(self.open_new_artist_dialog)
        header.addWidget(self._new_button)
        root.addLayout(header)

        # --- busca ---
        search_frame = QFrame()
        search_frame.setObjectName("card")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(14, 0, 8, 0)
        search_layout.setSpacing(8)
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("searchInput")
        self._search_edit.setPlaceholderText(
            "Buscar artista por nome, país ou observações…"
        )
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedHeight(38)
        search_layout.addWidget(self._search_edit)
        root.addWidget(search_frame)

        # --- pilha: vazio | grade | detalhe ---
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
        self._grid.setGridSize(QSize(214, 274))
        self._grid.setIconSize(QSize(160, 160))
        self._grid.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._grid.setMouseTracking(True)
        self._model = _ArtistListModel(self)
        self._grid.setModel(self._model)
        self._grid.setItemDelegate(ArtistCardDelegate(self._grid))
        self._grid.doubleClicked.connect(self._on_double_clicked)
        self._grid.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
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

        # topo: foto + identidade + ações
        top = QHBoxLayout()
        top.setSpacing(20)

        self._detail_photo = QLabel()
        self._detail_photo.setFixedSize(180, 180)
        self._detail_photo.setScaledContents(True)
        top.addWidget(self._detail_photo)

        info = QVBoxLayout()
        info.setSpacing(6)
        self._detail_name = QLabel("—")
        self._detail_name.setObjectName("pageTitle")
        self._detail_meta = QLabel("")
        self._detail_meta.setObjectName("pageSubtitle")
        info.addWidget(self._detail_name)
        info.addWidget(self._detail_meta)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._btn_enrich = QPushButton("Buscar online")
        self._btn_enrich.setIcon(icons.icon("globe", theme.color("text_muted"), 15))
        self._btn_enrich.setToolTip(
            "Consultar MusicBrainz/Wikipédia (nada é gravado sem autorização)"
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

        # biografia
        bio_label = QLabel("Biografia")
        bio_label.setObjectName("sectionTitle")
        layout.addWidget(bio_label)
        self._detail_bio = QPlainTextEdit()
        self._detail_bio.setReadOnly(True)
        self._detail_bio.setPlaceholderText(
            "Sem biografia. Use a edição manual ou aguarde a etapa de "
            "enriquecimento online."
        )
        self._detail_bio.setFixedHeight(130)
        layout.addWidget(self._detail_bio)

        # álbuns
        albums_label = QLabel("Álbuns")
        albums_label.setObjectName("sectionTitle")
        layout.addWidget(albums_label)
        self._detail_albums = QListWidget()
        self._detail_albums.setObjectName("compactList")
        self._detail_albums.setFixedHeight(170)
        self._detail_albums.itemDoubleClicked.connect(self._open_album)
        layout.addWidget(self._detail_albums)

        return widget

    # ------------------------------------------------------------ dados

    def refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        try:
            showing_detail = (
                self._current_artist_id is not None
                and self._stack.currentWidget() is self._detail
            )
            if showing_detail:
                self._populate_detail(self._current_artist_id)
                return
            with session_scope() as session:
                self._cards = CatalogRepository(session).artist_cards(self._text)
            self._model.set_cards(self._cards)

            total = len(self._cards)
            count = f"{total:,}".replace(",", ".")
            if self._text:
                self._subtitle.setText(f"{count} artista(s) para a busca atual")
            else:
                self._subtitle.setText(f"{count} artista(s) na coleção")

            if total == 0:
                if self._text:
                    self._empty.setText("Nenhum artista encontrado para a busca.")
                else:
                    self._empty.setText(
                        "Nenhum artista cadastrado ainda.\n"
                        "Cadastre um artista ou importe músicas para começar."
                    )
                self._stack.setCurrentWidget(self._empty)
            else:
                self._stack.setCurrentWidget(self._grid)
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar artistas")
            self._window.show_message("Erro ao carregar artistas", 4000)
        finally:
            self._loading = False

    def _apply_search(self) -> None:
        text = self._search_edit.text()
        if text == self._text:
            return
        self._text = text
        if self._current_artist_id is not None:
            self._back_to_grid()
        else:
            self.refresh()

    def _on_double_clicked(self, index) -> None:
        card = self._model.card_at(index)
        if card is not None:
            self.open_artist(card.id)

    def open_artist(self, artist_id: int) -> None:
        """Abre a vista de detalhe do artista."""
        self._current_artist_id = artist_id
        self._populate_detail(artist_id)
        self._stack.setCurrentWidget(self._detail)

    def _back_to_grid(self) -> None:
        self._current_artist_id = None
        self.refresh()

    def _populate_detail(self, artist_id: int) -> None:
        try:
            from sqlalchemy import func, select

            from ...database.models import Song

            with session_scope() as session:
                artist = session.get(Artist, artist_id)
                if artist is None:
                    self._back_to_grid()
                    return
                cards = CatalogRepository(session).album_cards(
                    artist_id=artist_id
                )
                total_songs = session.scalar(
                    select(func.count(Song.id)).where(
                        Song.artist_id == artist_id
                    )
                ) or 0
                photo_path = artist.photo_path
                name = artist.name
                country = artist.country
                formation_year = artist.formation_year
                biography = artist.biography or ""
                favorite = bool(artist.favorite)

            self._current_artist_id = artist_id
            self._detail_name.setText(name)
            meta_parts = []
            if country:
                meta_parts.append(country)
            if formation_year:
                meta_parts.append(f"desde {formation_year}")
            meta_parts.append(f"{total_songs} música(s)")
            meta_parts.append(f"{len(cards)} álbum(ns)")
            self._detail_meta.setText(" · ".join(meta_parts))
            self._detail_bio.setPlainText(biography)
            self._btn_favorite.setText(
                "Remover favorito" if favorite else "Favoritar"
            )
            self._detail_photo.setPixmap(cover_pixmap(photo_path, 180))

            self._detail_albums.clear()
            for card in cards:
                year = f" ({card.release_year})" if card.release_year else ""
                item = QListWidgetItem(
                    f"{card.title}{year} — {card.song_count} faixa(s)"
                )
                item.setData(Qt.ItemDataRole.UserRole, card.id)
                self._detail_albums.addItem(item)
            if not cards:
                self._detail_albums.addItem(
                    QListWidgetItem("Nenhum álbum cadastrado para este artista.")
                )
        except Exception:  # noqa: BLE001
            logger.exception("Falha ao carregar detalhe do artista")
            self._window.show_message("Erro ao carregar o artista", 4000)

    # ------------------------------------------------------------ ações

    def open_new_artist_dialog(self) -> None:
        from ..dialogs.artist_dialog import ArtistDialog

        dialog = ArtistDialog(self._window, artist_id=None, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("artists")

    def _edit_current(self) -> None:
        if self._current_artist_id is None:
            return
        from ..dialogs.artist_dialog import ArtistDialog

        dialog = ArtistDialog(
            self._window, artist_id=self._current_artist_id, parent=self
        )
        if dialog.exec():
            self._window.notify_data_changed("artists")

    def _enrich_current(self) -> None:
        """Consulta online e aplica só o que o usuário autorizar."""
        if self._current_artist_id is None:
            return
        from ..dialogs.enrich_dialog import run_enrichment

        applied = run_enrichment(
            self._window, "artist", self._current_artist_id, parent=self
        )
        if applied:
            self._populate_detail(self._current_artist_id)

    def _toggle_favorite(self) -> None:
        if self._current_artist_id is None:
            return
        with session_scope() as session:
            artist = session.get(Artist, self._current_artist_id)
            favorite = not bool(artist.favorite) if artist else False
        MusicService().set_artist_favorite(self._current_artist_id, favorite)
        self._window.show_message(
            "Artista favoritado" if favorite else "Artista removido dos favoritos"
        )
        self._populate_detail(self._current_artist_id)
        self._window.notify_data_changed("artists")

    def _view_songs(self) -> None:
        if self._current_artist_id is None:
            return
        artist_id = self._current_artist_id
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(artist_id=artist_id, text="")

    def _delete_current(self) -> None:
        if self._current_artist_id is None:
            return
        if self._delete_artist(self._current_artist_id):
            self._back_to_grid()
            self._window.notify_data_changed("artists")

    def _delete_artist(self, artist_id: int) -> bool:
        """Confirma e exclui; retorna True se excluiu."""
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.warning(
            self,
            "Excluir artista",
            "Excluir este artista da coleção?\n\n"
            "Artistas com músicas, álbuns ou CDs vinculados NÃO podem ser "
            "excluídos (o banco bloqueia).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            MusicService().delete_artist(artist_id)
            self._window.show_message("Artista excluído")
            return True
        except ValidationError as exc:
            QMessageBox.information(self, "Exclusão bloqueada", str(exc))
            return False

    def _open_album(self, item: QListWidgetItem) -> None:
        album_id = item.data(Qt.ItemDataRole.UserRole)
        if album_id is None:
            return
        self._window.navigate("albums")
        page = self._window._pages.get("albums")
        if page is not None:
            method = getattr(page, "open_album", None)
            if callable(method):
                method(int(album_id))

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

        add("Ver detalhe", "external", lambda: self.open_artist(card.id))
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

    # ações a partir da grade (sem abrir o detalhe)
    def _edit_id(self, artist_id: int) -> None:
        from ..dialogs.artist_dialog import ArtistDialog

        dialog = ArtistDialog(self._window, artist_id=artist_id, parent=self)
        if dialog.exec():
            self._window.notify_data_changed("artists")

    def _favorite_id(self, artist_id: int) -> None:
        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            favorite = not bool(artist.favorite) if artist else False
        MusicService().set_artist_favorite(artist_id, favorite)
        self._window.show_message(
            "Artista favoritado" if favorite else "Artista removido dos favoritos"
        )
        self._window.notify_data_changed("artists")

    def _songs_of(self, artist_id: int) -> None:
        self._window.navigate("library")
        page = self._window._pages.get("library")
        if page is not None:
            page.apply_filters(artist_id=artist_id, text="")

    def _delete_id(self, artist_id: int) -> None:
        if self._delete_artist(artist_id):
            if (
                self._stack.currentWidget() is self._detail
                and self._current_artist_id == artist_id
            ):
                self._back_to_grid()
            self._window.notify_data_changed("artists")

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
        self._detail_albums.viewport().update()


class _ArtistListModel(QAbstractListModel):
    """Modelo leve da grade de artistas."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: list[ArtistCard] = []

    def set_cards(self, cards: list[ArtistCard]) -> None:
        self.beginResetModel()
        self._cards = list(cards)
        self.endResetModel()

    def card_at(self, index) -> ArtistCard | None:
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
            return card.name
        if role == Qt.ItemDataRole.UserRole:
            return card
        if role == Qt.ItemDataRole.ToolTipRole:
            return (
                f"{card.name} — {card.song_count} música(s), "
                f"{card.album_count} álbum(ns)"
            )
        return None
