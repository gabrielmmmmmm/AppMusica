"""Configuração central de logs do aplicativo.

- arquivo rotativo em ``<data>/logs/app.log`` (sempre UTF-8);
- saída no console apenas em nível DEBUG (durante desenvolvimento);
- erros não derrubam o aplicativo: exceções ficam registradas no log.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .paths import logs_dir

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_CONFIGURED = False


def setup_logging(level: int = logging.DEBUG, console: bool = True) -> None:
    """Configura o logging uma única vez (idempotente)."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    formatter = logging.Formatter(_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")

    try:
        log_file: Path = logs_dir() / "app.log"
        file_handler = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:  # pragma: no cover - diretório indisponível
        pass

    if console:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setLevel(logging.DEBUG if level <= logging.DEBUG else logging.WARNING)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    # Silencia avisos excessivos de bibliotecas de terceiros
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("PIL").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
