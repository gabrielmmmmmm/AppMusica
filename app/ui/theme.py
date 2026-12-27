"""Temas visuais (QSS) e paletas de cores do aplicativo.

- ``apply_theme(app, name)`` carrega o arquivo ``assets/themes/<name>.qss``
  e aplica na aplicação inteira;
- ``PALETTES`` expõe as cores em código para pintura personalizada
  (gráficos do dashboard, placeholders, capas).
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from ..core.paths import assets_dir
from ..core import config
from . import icons

logger = logging.getLogger(__name__)

# --------------------------------------------------------------- paletas

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "window": "#101218",
        "sidebar": "#0b0d12",
        "card": "#171a22",
        "card_hover": "#1b1f29",
        "border": "#232735",
        "border_strong": "#2d3242",
        "text": "#e6e8ee",
        "text_strong": "#ffffff",
        "text_muted": "#8b93a3",
        "text_faint": "#6b7280",
        "accent": "#7c6cff",
        "accent_hover": "#8d7eff",
        "accent_soft": "rgba(124, 108, 255, 0.16)",
        "accent_text": "#b3a9ff",
        "green": "#35c48d",
        "blue": "#4f9cf9",
        "amber": "#e8a94f",
        "pink": "#e56ba8",
        "red": "#e45454",
        "chart_grid": "#232735",
        "chart_label": "#8b93a3",
    },
    "light": {
        "window": "#f4f5f8",
        "sidebar": "#ffffff",
        "card": "#ffffff",
        "card_hover": "#fafaff",
        "border": "#e3e6ec",
        "border_strong": "#d7dbe3",
        "text": "#232733",
        "text_strong": "#171a22",
        "text_muted": "#6b7280",
        "text_faint": "#8b93a3",
        "accent": "#6c5ce7",
        "accent_hover": "#7d6ef0",
        "accent_soft": "rgba(108, 92, 231, 0.12)",
        "accent_text": "#5b4bd6",
        "green": "#10b981",
        "blue": "#3b82f6",
        "amber": "#d97706",
        "pink": "#db2777",
        "red": "#dc2626",
        "chart_grid": "#e3e6ec",
        "chart_label": "#6b7280",
    },
}

# Paleta ativa (usada pela pintura personalizada de gráficos etc.)
_current_theme = "dark"

# Cores da série usadas nos gráficos (funcionam nos dois temas)
CHART_SERIES: list[str] = [
    "#7c6cff", "#4f9cf9", "#35c48d", "#e8a94f",
    "#e56ba8", "#5ec8e5", "#9d7bff", "#f27d72",
]


def current_theme() -> str:
    return _current_theme


def palette() -> dict[str, str]:
    """Paleta do tema ativo (para pintura personalizada)."""
    return PALETTES[_current_theme]


def color(key: str, fallback: str = "#888888") -> str:
    return palette().get(key, fallback)


def qcolor(key: str, fallback: str = "#888888") -> QColor:
    return QColor(color(key, fallback))


# --------------------------------------------------------------- aplicação


def load_stylesheet(theme_name: str) -> str:
    """Lê o arquivo QSS do tema (fallback: escuro)."""
    qss_path = assets_dir() / "themes" / f"{theme_name}.qss"
    if not qss_path.exists():
        qss_path = assets_dir() / "themes" / "dark.qss"
    try:
        return qss_path.read_text(encoding="utf-8")
    except OSError:
        logger.exception("Não foi possível ler o tema %s", theme_name)
        return ""


def apply_theme(app: QApplication, theme_name: str | None = None) -> str:
    """Aplica o tema na aplicação e retorna o nome aplicado."""
    global _current_theme
    name = theme_name or config.DEFAULT_SETTINGS["theme"]  # type: ignore[assignment]
    if name not in PALETTES:
        name = "dark"
    _current_theme = str(name)
    qss = load_stylesheet(str(name))
    arrow = _combo_arrow_path(str(name))
    if arrow:
        qss = qss.replace("__COMBO_ARROW__", arrow)
    app.setStyleSheet(qss)
    icons.clear_cache()
    _apply_base_font(app)
    logger.info("Tema aplicado: %s", name)
    return str(name)


def _combo_arrow_path(theme_name: str) -> str | None:
    """Gera (uma vez) a setinha dos combos na cor do tema; retorna a URL."""
    try:
        from ..core.paths import cache_dir

        path = cache_dir() / f"combo_arrow_{theme_name}.png"
        if not path.exists():
            color = PALETTES[theme_name]["text_muted"]
            pm = icons.pixmap("chevron-down", color, 14)
            if pm.isNull():
                return None
            pm.save(str(path), "PNG")
        return path.resolve().as_posix()
    except Exception:  # noqa: BLE001
        logger.exception("Não foi possível gerar a seta dos combos")
        return None


def _apply_base_font(app: QApplication) -> None:
    """Fonte padrão legível (com fallback entre sistemas)."""
    for family in ("Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"):
        if _font_exists(family):
            font = QFont(family, 10)
            font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            app.setFont(font)
            return


def _font_exists(family: str) -> bool:
    from PySide6.QtGui import QFontDatabase

    return family in QFontDatabase.families()


def theme_icon(name: str, size: int = 20, accent: bool = False) -> Any:
    """Ícone na cor do tema atual (ou no acento, se solicitado)."""
    key = "accent_text" if accent else "text_muted"
    return icons.icon(name, color(key), size)
