"""Testes de backup, verificação, restauração e backup automático."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


@pytest.fixture()
def backup_service(db):
    from app.services.backup_service import BackupService

    return BackupService()


def _titles(path: Path) -> list[str]:
    conn = sqlite3.connect(str(path))
    try:
        return [row[0] for row in conn.execute("SELECT title FROM songs")]
    finally:
        conn.close()


def test_backup_now_creates_valid_file(backup_service, db, music):
    music.create_song({"title": "Única", "artist_name": "Z"})
    target = backup_service.backup_now(reason="manual")
    assert target.exists()
    assert backup_service.verify(target) is True
    assert _titles(target) == ["Única"]
    assert [e.path for e in backup_service.list_backups()] == [target]


def test_backups_in_same_second_do_not_overwrite(backup_service, db, music):
    """Dois backups criados no mesmo segundo não podem se sobrescrever."""
    music.create_song({"title": "Um", "artist_name": "Z"})
    first = backup_service.backup_now(reason="manual")
    second = backup_service.backup_now(reason="manual")
    assert first != second
    assert first.exists() and second.exists()
    assert _titles(first) == ["Um"]


def test_verify_rejects_corrupted_file(backup_service, db, tmp_path):
    broken = tmp_path / "quebrado.db"
    broken.write_bytes(b"isto nao e um banco")
    assert backup_service.verify(broken) is False
    with pytest.raises(ValueError, match="corrompido"):
        backup_service.restore(broken)


def test_restore_reverts_changes_and_keeps_safety_backup(
    backup_service, db, music
):
    music.create_song({"title": "Original", "artist_name": "Z"})
    snapshot = backup_service.backup_now(reason="manual")

    music.create_song({"title": "Nova depois", "artist_name": "Z"})
    from app.database.connection import session_scope
    from app.database.models import Song

    with session_scope() as session:
        assert session.query(Song).count() == 2

    backup_service.restore(snapshot)

    with session_scope() as session:
        titles = [s.title for s in session.query(Song).all()]
    assert titles == ["Original"]

    # a restauração gerou backup de segurança do estado anterior
    names = [e.path.name for e in backup_service.list_backups()]
    assert len(names) >= 2


def test_auto_backup_gating(backup_service, db, music):
    from app.services.settings_service import SettingsService

    settings = SettingsService()
    music.create_song({"title": "A", "artist_name": "Z"})

    settings.set("auto_backup_enabled", False)
    assert backup_service.maybe_auto_backup() is None

    settings.set("auto_backup_enabled", True)
    settings.set("auto_backup_interval_days", 7)
    settings.set("last_backup_at", None)
    first = backup_service.maybe_auto_backup()
    assert first is not None and first.exists()
    assert backup_service.maybe_auto_backup() is None  # dentro do intervalo

    settings.set(
        "last_backup_at",
        (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(),
    )
    assert backup_service.maybe_auto_backup() is not None  # vencido


def test_format_size(backup_service):
    assert backup_service.format_size(500) == "500 B"
    assert backup_service.format_size(2048) == "2.0 KB"
    assert backup_service.format_size(5 * 1_048_576) == "5.0 MB"
