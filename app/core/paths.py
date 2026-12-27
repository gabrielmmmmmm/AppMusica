"""Localização de diretórios do aplicativo — multiplataforma.

Regras:
- nunca usar caminhos absolutos fixos;
- usar ``pathlib.Path`` em todo o código;
- usar ``QStandardPaths`` quando o Qt estiver disponível (comportamento
  nativo no Windows e no Linux), com fallback puro-Python para testes
  fora da interface gráfica.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .config import (
    ALBUM_COVERS_SUBDIR,
    APP_SLUG,
    ARTIST_PHOTOS_SUBDIR,
    BACKUPS_DIR_NAME,
    CACHE_DIR_NAME,
    COVERS_DIR_NAME,
    DB_FILE_NAME,
    LOGS_DIR_NAME,
)

_APP_NAME_SET = False


def _qt_data_location() -> Path | None:
    """Retorna o diretório de dados indicado pelo Qt, se disponível.

    Só usa o Qt quando já existe um ``QCoreApplication`` com o nome da
    aplicação definido — sem isso, o ``QStandardPaths`` retorna um
    caminho genérico (sem a pasta do aplicativo). Fora da UI vale o
    fallback puro-Python, que segue o mesmo padrão de localização.
    """
    global _APP_NAME_SET
    try:
        from PySide6.QtCore import QCoreApplication, QStandardPaths

        if QCoreApplication.instance() is None:
            return None
        if not _APP_NAME_SET:
            # Apenas o nome da aplicação (sem organizationName) para que o
            # resultado seja ``<base>/MusicCollectionManager`` em ambos OS.
            QCoreApplication.setApplicationName(APP_SLUG)
            _APP_NAME_SET = True
        location = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        if location:
            return Path(location)
    except Exception:  # pragma: no cover - Qt indisponível fora da UI
        return None
    return None


def _fallback_data_location() -> Path:
    """Fallback puro-Python (testes, ambientes sem Qt)."""
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_SLUG
    # Linux / macOS (XDG Base Directory Specification)
    # Mesmo nome usado pelo Qt (APP_SLUG) para que o resultado seja idêntico
    # nas duas fontes — evita diretórios divididos.
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / APP_SLUG
    return Path.home() / ".local" / "share" / APP_SLUG


def data_dir() -> Path:
    """Diretório raiz de dados do aplicativo (criado sob demanda)."""
    path = _qt_data_location() or _fallback_data_location()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    """Caminho completo do banco SQLite."""
    return data_dir() / DB_FILE_NAME


def covers_dir() -> Path:
    return _ensure(data_dir() / COVERS_DIR_NAME)


def album_covers_dir() -> Path:
    return _ensure(covers_dir() / ALBUM_COVERS_SUBDIR)


def artist_photos_dir() -> Path:
    return _ensure(covers_dir() / ARTIST_PHOTOS_SUBDIR)


def backups_dir() -> Path:
    return _ensure(data_dir() / BACKUPS_DIR_NAME)


def cache_dir() -> Path:
    return _ensure(data_dir() / CACHE_DIR_NAME)


def logs_dir() -> Path:
    return _ensure(data_dir() / LOGS_DIR_NAME)


def ensure_all_dirs() -> None:
    """Cria toda a estrutura de diretórios na primeira inicialização."""
    data_dir()
    album_covers_dir()
    artist_photos_dir()
    backups_dir()
    cache_dir()
    logs_dir()


def assets_dir() -> Path:
    """Diretório de assets do aplicativo (ícones, temas, imagens).

    Compatível com execução normal e com bundle do PyInstaller.
    """
    if hasattr(sys, "_MEIPASS"):  # PyInstaller
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).resolve().parents[2] / "assets"


def _ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
