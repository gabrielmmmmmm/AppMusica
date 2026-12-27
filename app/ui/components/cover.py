"""Carregamento e cache de capas/imagens da coleção.

- resolve caminhos relativos ao diretório de dados do aplicativo;
- aplica cache por (caminho, tamanho, data de modificação);
- gera um placeholder elegante quando não há capa.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from ...core.paths import data_dir


def resolve_image_path(path: str | None) -> Path | None:
    """Caminho absoluto da imagem, ou ``None`` se não existir.

    Caminhos relativos são resolvidos contra o diretório de dados
    (multiplataforma — nunca caminho absoluto fixo no banco).
    """
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = data_dir() / candidate
    try:
        return candidate if candidate.exists() else None
    except OSError:
        return None


def relative_if_possible(path: Path) -> str:
    """Converte para caminho relativo ao diretório de dados quando possível."""
    try:
        return str(path.resolve().relative_to(data_dir().resolve()))
    except (ValueError, OSError):
        return str(path)


@lru_cache(maxsize=1024)
def _load(path_str: str, size: int, mtime: float, dpr: float) -> QPixmap | None:
    try:
        source = QPixmap(path_str)
    except Exception:
        return None
    if source.isNull():
        return None
    target = max(1, int(round(size * dpr)))
    scaled = source.scaled(
        target, target,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    # centraliza (recorte) para ficar quadrado
    if scaled.width() != scaled.height():
        side = min(scaled.width(), scaled.height())
        x = (scaled.width() - side) // 2
        y = (scaled.height() - side) // 2
        scaled = scaled.copy(x, y, side, side)
    scaled.setDevicePixelRatio(dpr)
    return scaled


def cover_pixmap(path: str | None, size: int) -> QPixmap:
    """Capa redimensionada (com placeholder quando ausente)."""
    resolved = resolve_image_path(path)
    if resolved is None:
        return placeholder_cover(size)
    try:
        mtime = resolved.stat().st_mtime
    except OSError:
        return placeholder_cover(size)
    dpr = _dpr()
    result = _load(str(resolved), size, mtime, dpr)
    return result if result is not None else placeholder_cover(size)


@lru_cache(maxsize=4)
def placeholder_cover(size: int) -> QPixmap:
    """Placeholder: fundo do card com ícone de música centralizado."""
    from .. import icons

    dpr = _dpr()
    target = max(1, int(round(size * dpr)))
    pm = QPixmap(target, target)
    pm.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    rect = QRectF(0, 0, target, target)
    path = QPainterPath()
    path.addRoundedRect(rect, 12 * dpr, 12 * dpr)

    dark = theme_is_dark()
    bg = "#1b1f29" if dark else "#eceef4"
    painter.fillPath(path, QBrush(QColor(bg)))

    icon_color = "#4a5165" if dark else "#a9b0c0"
    icon_size = int(size * 0.42)
    icon_pm = icons.pixmap("music", icon_color, icon_size)
    if not icon_pm.isNull():
        x = (target - icon_pm.width()) / 2
        y = (target - icon_pm.height()) / 2
        painter.drawPixmap(int(x), int(y), icon_pm)
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def theme_is_dark() -> bool:
    try:
        from .. import theme

        return theme.current_theme() == "dark"
    except Exception:
        return True


def _dpr() -> float:
    try:
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            return float(screen.devicePixelRatio())
    except Exception:
        pass
    return 1.0


def clear_cache() -> None:
    """Limpa o cache de imagens (após baixar/substituir uma capa)."""
    _load.cache_clear()
    placeholder_cover.cache_clear()
