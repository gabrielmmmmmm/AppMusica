"""Fábrica de ícones SVG com cor dinâmica.

Os ícones vivem em ``assets/icons/*.svg`` com ``stroke="currentColor"``.
Este módulo substitui ``currentColor`` pela cor desejada e renderiza para
``QPixmap``/``QIcon`` (com cache — os ícones são reaproveitados em toda
a interface).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..core.paths import assets_dir


@lru_cache(maxsize=1024)
def _render_pixmap(name: str, color: str, size: int, dpr: float) -> QPixmap | None:
    svg_path: Path = assets_dir() / "icons" / f"{name}.svg"
    if not svg_path.exists():
        return None
    try:
        text = svg_path.read_text(encoding="utf-8").replace("currentColor", color)
    except OSError:
        return None

    renderer = QSvgRenderer(QByteArray(text.encode("utf-8")))
    if not renderer.isValid():
        return None

    width = max(1, int(round(size * dpr)))
    pixmap = QPixmap(width, width)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def icon(name: str, color: str = "#9aa2b1", size: int = 20) -> QIcon:
    """Retorna um ``QIcon`` para o ícone ``name`` na cor/color tamanho."""
    dpr = _screen_dpr()
    pixmap = _render_pixmap(name, color, size, dpr)
    if pixmap is None:
        return QIcon()
    return QIcon(pixmap)


def pixmap(name: str, color: str = "#9aa2b1", size: int = 20) -> QPixmap:
    """Retorna o ``QPixmap`` do ícone (vazio se não existir)."""
    result = _render_pixmap(name, color, size, _screen_dpr())
    return result if result is not None else QPixmap()


def colored(icon_obj: QIcon, color: str, size: int = 20) -> QIcon:
    """Recolore um ``QIcon`` existente (para ícones já carregados)."""
    return icon(icon_obj.name(), color, size) if icon_obj.name() else icon_obj


def _screen_dpr() -> float:
    """Device pixel ratio da tela principal (telas HiDPI)."""
    try:
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            return float(screen.devicePixelRatio())
    except Exception:  # pragma: no cover - sem aplicação Qt
        pass
    return 1.0


def clear_cache() -> None:
    """Limpa o cache de ícones (usado ao trocar de tema)."""
    _render_pixmap.cache_clear()


def tint_pixmap(pm: QPixmap, color: str) -> QPixmap:
    """Aplica uma cor sólida a um pixmap preservando o alfa."""
    if pm.isNull():
        return pm
    tinted = QPixmap(pm.size())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.drawPixmap(0, 0, pm)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), QColor(color))
    painter.end()
    tinted.setDevicePixelRatio(pm.devicePixelRatio())
    return tinted
