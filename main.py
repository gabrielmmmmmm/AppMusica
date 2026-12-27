"""Ponto de entrada do Music Collection Manager.

Ordem de inicialização (importante para os caminhos de dados):
1. cria a ``QApplication`` (define o nome usado pelo ``QStandardPaths``);
2. configura logs e diretórios de dados;
3. cria/verifica o banco (``init_db``) e aplica migrações pendentes;
4. aplica o tema e abre a janela principal.
"""

from __future__ import annotations

import logging
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from app.core import config
from app.core.logging_setup import get_logger, setup_logging
from app.core.paths import ensure_all_dirs

logger = get_logger(__name__)


def _install_excepthook() -> None:
    """Registra exceções não tratadas no log (não fecha o aplicativo)."""

    def _hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical(
            "Exceção não tratada:\n%s",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
        )

    sys.excepthook = _hook


def main() -> int:
    # Política de escala para telas HiDPI (Windows/Linux)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_SLUG)
    app.setApplicationDisplayName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setOrganizationName(config.ORG_NAME)

    setup_logging()
    _install_excepthook()
    logger.info("Iniciando %s v%s", config.APP_NAME, config.APP_VERSION)

    # Diretórios de dados + banco (criação automática na 1ª inicialização)
    ensure_all_dirs()
    from app.database.connection import init_db

    init_db()

    # Migrações pendentes (Alembic) — tolera bancos recém-criados
    try:
        from app.database.migrations import upgrade_if_needed

        upgrade_if_needed()
    except Exception:
        logger.exception("Falha ao aplicar migrações; seguindo com o schema atual")

    # Tema persistido
    try:
        from app.services.settings_service import SettingsService

        saved_theme = str(SettingsService().get("theme", config.DEFAULT_SETTINGS["theme"]))
    except Exception:
        logger.exception("Falha ao ler configurações; usando tema padrão")
        saved_theme = str(config.DEFAULT_SETTINGS["theme"])
    from app.ui import theme

    theme.apply_theme(app, saved_theme)

    from app.ui.main_window import MainWindow

    window = MainWindow()
    window.show()

    logger.info("Interface pronta")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
