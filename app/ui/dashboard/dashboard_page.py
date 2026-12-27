"""Página do dashboard: estatísticas, gráficos e álbuns recentes.

- cartões de estatísticas atualizados automaticamente quando os dados
  mudam (sinal ``data_changed`` da janela principal);
- 5 gráficos (gêneros, artistas, décadas, mídia, formatos);
- seção de álbuns recentemente cadastrados com capas;
- estado inicial com ações rápidas quando a coleção está vazia.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core import config
from ...database.connection import session_scope
from ...repositories.stats_repository import StatsRepository
from .. import icons, theme
from ..components.charts import BarChart, DonutChart
from ..components.cover import cover_pixmap

logger = logging.getLogger(__name__)


def _fmt(value: int) -> str:
    """Formata número no padrão pt-BR (1.234)."""
    return f"{value:,}".replace(",", ".")


class StatCard(QFrame):
    """Cartão de estatística com ícone, valor e rótulo."""

    def __init__(self, label: str, icon_name: str, accent: str, parent=None):
        super().__init__(parent)
        self.setObjectName("statCard")
        self.setProperty("accent", accent)
        self.setMinimumHeight(96)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        icon_label = QLabel()
        icon_label.setFixedSize(34, 34)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        color_key = "accent" if accent == "violet" else accent
        icon_label.setPixmap(icons.pixmap(icon_name, theme.color(color_key), 18))
        icon_label.setStyleSheet(
            f"background-color: {theme.color('accent_soft')}; border-radius: 9px;"
        )
        layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)
        self.value_label = QLabel("0")
        self.value_label.setObjectName("statValue")
        self.label_text = QLabel(label)
        self.label_text.setObjectName("statLabel")
        text_layout.addWidget(self.value_label)
        text_layout.addWidget(self.label_text)
        layout.addLayout(text_layout)
        layout.addStretch(1)

    def set_value(self, value: int) -> None:
        self.value_label.setText(_fmt(value))

    def refresh_icon(self, icon_name: str, accent: str) -> None:
        color_key = "accent" if accent == "violet" else accent
        icon_label = self.findChildren(QLabel)[0]
        icon_label.setPixmap(icons.pixmap(icon_name, theme.color(color_key), 18))
        icon_label.setStyleSheet(
            f"background-color: {theme.color('accent_soft')}; border-radius: 9px;"
        )


class AlbumCard(QFrame):
    """Cartão de álbum recente (capa + título + artista)."""

    def __init__(self, album, owner=None, parent=None):
        super().__init__(parent)
        self.album_id = album.id
        self._owner = owner
        self.setObjectName("albumCard")
        self.setFixedSize(158, 214)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 12)
        layout.setSpacing(8)

        self.cover_label = QLabel()
        self.cover_label.setFixedSize(138, 138)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = cover_pixmap(album.cover_path, 138)
        self.cover_label.setPixmap(pm)
        layout.addWidget(self.cover_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        title = QLabel(album.title)
        title.setObjectName("sectionTitle")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        title.setWordWrap(False)
        title.setToolTip(album.title)
        layout.addWidget(title)

        artist_name = album.artist.name if album.artist is not None else "—"
        year = f" · {album.release_year}" if album.release_year else ""
        subtitle = QLabel(f"{artist_name}{year}")
        subtitle.setObjectName("hint")
        subtitle.setToolTip(f"{artist_name}{year}")
        layout.addWidget(subtitle)
        layout.addStretch(1)

    def mousePressEvent(self, event) -> None:  # noqa: N802 (API Qt)
        if event.button() == Qt.MouseButton.LeftButton and self._owner is not None:
            self._owner.open_album(self.album_id)
        super().mousePressEvent(event)


class DashboardPage(QWidget):
    """Página inicial com visão geral da coleção."""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._build_ui()

        window.data_changed.connect(self._on_data_changed)
        window.theme_changed.connect(self._on_theme_changed)

        # primeira carga (assíncrona para não atrasar a abertura da janela)
        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------ construção

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(18)

        # cabeçalho
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("Dashboard")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Visão geral da sua coleção musical")
        subtitle.setObjectName("pageSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self._refresh_button = QPushButton("Atualizar")
        self._refresh_button.setIcon(icons.icon("refresh", theme.color("text_muted"), 16))
        self._refresh_button.clicked.connect(self.refresh)
        header.addWidget(self._refresh_button)
        outer.addLayout(header)

        # área rolável
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll, 1)

        content = QWidget()
        scroll.setWidget(content)
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 0, 4, 12)
        self._content_layout.setSpacing(18)

        # estado inicial (ação rápida) — visível só com coleção vazia
        self._empty_card = QFrame()
        self._empty_card.setObjectName("card")
        empty_layout = QHBoxLayout(self._empty_card)
        empty_layout.setContentsMargins(20, 16, 20, 16)
        empty_layout.setSpacing(12)
        empty_text = QVBoxLayout()
        empty_text.setSpacing(4)
        empty_title = QLabel("Sua coleção está vazia")
        empty_title.setObjectName("sectionTitle")
        empty_hint = QLabel(
            "Cadastre a primeira música manualmente ou importe arquivos "
            "de áudio do seu computador."
        )
        empty_hint.setObjectName("hint")
        empty_hint.setWordWrap(True)
        empty_text.addWidget(empty_title)
        empty_text.addWidget(empty_hint)
        empty_layout.addLayout(empty_text)
        empty_layout.addStretch(1)
        btn_new = QPushButton("Cadastrar música")
        btn_new.setObjectName("primary")
        btn_new.clicked.connect(self._action_new_song)
        empty_layout.addWidget(btn_new)
        btn_import = QPushButton("Importar arquivos")
        btn_import.clicked.connect(self._action_import)
        empty_layout.addWidget(btn_import)
        self._content_layout.addWidget(self._empty_card)

        # cartões de estatísticas
        self._stats_grid = QGridLayout()
        self._stats_grid.setSpacing(14)
        self._cards: dict[str, StatCard] = []
        self._build_stat_cards()
        self._content_layout.addLayout(self._stats_grid)

        # gráficos
        self._build_charts()

        # álbuns recentes
        self._build_recent_section()

    def _build_stat_cards(self) -> None:
        specs: list[tuple[str, str, str, str]] = [
            ("songs", "Músicas", "music", "violet"),
            ("artists", "Artistas", "artists", "blue"),
            ("albums", "Álbuns", "albums", "green"),
            ("cds", "CDs", "cd", "amber"),
            ("hard_drives", "HDs", "hdd", "pink"),
            ("genres", "Gêneros", "genres", "blue"),
            ("digital", "Digitais", "download", "green"),
            ("physical", "Físicas", "database", "violet"),
            ("recent", "Recentes (30d)", "clock", "amber"),
            ("favorites", "Favoritos", "star", "pink"),
        ]
        columns = 5
        for index, (key, label, icon_name, accent) in enumerate(specs):
            card = StatCard(label, icon_name, accent)
            card.set_value(0)
            self._cards.append(card)
            self._stats_grid.addWidget(
                card, index // columns, index % columns
            )
            # preenche a linha inteira
            card.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
        self._card_keys = [key for key, *_ in specs]

    def _build_charts(self) -> None:
        grid = QGridLayout()
        grid.setSpacing(14)

        self._chart_genre = self._chart_card("Músicas por gênero", "bar")
        self._chart_artists = self._chart_card("Artistas com mais músicas", "bar")
        self._chart_decades = self._chart_card("Álbuns por década", "bar")
        self._chart_media = self._chart_card("Coleção: CDs vs HDs", "donut")
        self._chart_formats = self._chart_card("Músicas por formato", "bar")

        grid.addWidget(self._chart_genre, 0, 0)
        grid.addWidget(self._chart_artists, 0, 1)
        grid.addWidget(self._chart_decades, 1, 0)
        grid.addWidget(self._chart_media, 1, 1)
        grid.addWidget(self._chart_formats, 2, 0, 1, 2)
        self._content_layout.addLayout(grid)

    def _chart_card(self, title: str, kind: str) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(10)

        label = QLabel(title)
        label.setObjectName("sectionTitle")
        layout.addWidget(label)

        chart = DonutChart() if kind == "donut" else BarChart()
        layout.addWidget(chart)
        card.chart = chart
        return card

    def _build_recent_section(self) -> None:
        section = QFrame()
        section.setObjectName("card")
        layout = QVBoxLayout(section)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Álbuns recentes")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        see_all = QPushButton("Ver todos os álbuns")
        see_all.setObjectName("ghost")
        see_all.clicked.connect(lambda: self._window.navigate("albums"))
        header.addWidget(see_all)
        layout.addLayout(header)

        self._recent_flow = QHBoxLayout()
        self._recent_flow.setSpacing(14)
        self._recent_flow.addStretch(1)
        self._recent_container = QWidget()
        self._recent_container.setLayout(self._recent_flow)
        self._recent_scroll = QScrollArea()
        self._recent_scroll.setWidgetResizable(True)
        self._recent_scroll.setWidget(self._recent_container)
        self._recent_scroll.setFixedHeight(248)
        self._recent_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._recent_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._recent_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        layout.addWidget(self._recent_scroll)

        self._recent_empty = QLabel("Nenhum álbum cadastrado ainda.")
        self._recent_empty.setObjectName("hint")
        layout.addWidget(self._recent_empty)

        self._recent_section = section
        self._content_layout.addWidget(section)

    # ------------------------------------------------------------ ações

    def _action_new_song(self) -> None:
        self._window.navigate("library")
        page = getattr(self._window, "_pages", {}).get("library")
        method = getattr(page, "open_new_song_dialog", None) if page else None
        if callable(method):
            method()

    def _action_import(self) -> None:
        self._window.navigate("library")
        page = getattr(self._window, "_pages", {}).get("library")
        method = getattr(page, "open_import_dialog", None) if page else None
        if callable(method):
            method()

    def open_album(self, album_id: int) -> None:
        self._window.navigate("albums")
        page = getattr(self._window, "_pages", {}).get("albums")
        method = getattr(page, "open_album", None) if page else None
        if callable(method):
            method(album_id)

    # ------------------------------------------------------------ atualização

    def refresh(self) -> None:
        try:
            with session_scope() as session:
                repo = StatsRepository(session)
                stats = repo.overview()
                genres = repo.songs_by_genre()
                artists = repo.top_artists()
                decades = repo.albums_by_decade()
                media = repo.media_distribution()
                formats = repo.songs_by_format()
                recent_albums = repo.recent_albums(12)
                stats["favorites"] = repo.favorites_count()
        except Exception:
            logger.exception("Falha ao carregar estatísticas do dashboard")
            self._window.show_message("Erro ao carregar estatísticas", 4000)
            return

        self._apply_stats(stats, genres, artists, decades, media, formats,
                          recent_albums)

    def _apply_stats(self, stats, genres, artists, decades, media, formats,
                     recent_albums) -> None:
        for key, card in zip(self._card_keys, self._cards):
            card.set_value(int(stats.get(key, 0)))

        # estado vazio
        self._empty_card.setVisible(int(stats.get("songs", 0)) == 0)

        self._chart_genre.chart.set_data(genres)
        self._chart_artists.chart.set_data(artists)
        self._chart_decades.chart.set_data(decades)
        self._chart_media.chart.set_data(media)
        self._chart_formats.chart.set_data(formats)

        # álbuns recentes
        while self._recent_flow.count():
            item = self._recent_flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for album in recent_albums:
            self._recent_flow.addWidget(AlbumCard(album, owner=self))
        self._recent_flow.addStretch(1)
        self._recent_empty.setVisible(not recent_albums)
        self._recent_scroll.setVisible(bool(recent_albums))

    def _on_data_changed(self, _entity: str) -> None:
        # a janela já chama refresh() na página ativa; nada a fazer aqui
        pass

    def _on_theme_changed(self) -> None:
        for card in self._cards:
            # repintar cartões (cores do tema mudaram)
            card.update()
        for chart_card in (
            self._chart_genre, self._chart_artists, self._chart_decades,
            self._chart_media, self._chart_formats,
        ):
            chart_card.chart.theme_changed()
        # recarregar capas (placeholder muda com o tema)
        self.refresh()

    def on_activated(self) -> None:
        self.refresh()
