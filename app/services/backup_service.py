"""Backup e restauração do banco de dados.

- backup consistente via API de backup do próprio SQLite (seguro com WAL);
- listagem dos backups disponíveis;
- restauração com verificação de integridade + backup de segurança prévio;
- backup automático configurável (frequência em dias).

Nenhuma operação destrutiva acontece sem verificação prévia.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core.paths import backups_dir, db_path
from ..database.models import AuditAction
from .audit_service import log_action
from .settings_service import SettingsService

logger = logging.getLogger(__name__)

_BACKUP_PREFIX = "music_collection_backup_"
MAX_AUTO_BACKUPS = 30  # mantém os 30 backups automáticos mais recentes


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    size: int
    modified_at: datetime
    valid: bool | None = None  # None = ainda não verificado


class BackupService:
    """Gerencia backups do banco ``music_collection.db``."""

    # ------------------------------------------------------------ criação

    def backup_now(self, reason: str = "manual") -> Path:
        """Cria um backup consistente do banco e retorna o caminho."""
        source = db_path()
        if not source.exists():
            raise FileNotFoundError(f"Banco de dados não encontrado: {source}")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = backups_dir() / f"{_BACKUP_PREFIX}{stamp}.db"
        # dois backups no mesmo segundo não podem se sobrescrever
        # (ex.: backup de segurança imediatamente após outro)
        counter = 1
        while target.exists():
            target = backups_dir() / f"{_BACKUP_PREFIX}{stamp}_{counter}.db"
            counter += 1

        # API de backup do SQLite: consistente mesmo com WAL ativo
        src_conn = sqlite3.connect(str(source))
        try:
            dst_conn = sqlite3.connect(str(target))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src_conn.close()

        size = target.stat().st_size
        logger.info("Backup criado (%s): %s (%d bytes)", reason, target.name, size)
        log_action(
            AuditAction.BACKUP,
            entity_type="database",
            details={"reason": reason, "file": target.name, "size": size},
        )

        if reason == "auto":
            SettingsService().set(
                "last_backup_at", datetime.now(timezone.utc).isoformat()
            )
            self._prune_auto_backups()
        return target

    def _prune_auto_backups(self) -> None:
        """Mantém apenas os backups automáticos mais recentes."""
        entries = self.list_backups()
        auto = [e for e in entries if e.path.name.startswith(_BACKUP_PREFIX)]
        for entry in auto[MAX_AUTO_BACKUPS:]:
            try:
                entry.path.unlink()
                logger.info("Backup antigo removido: %s", entry.path.name)
            except OSError:
                logger.warning("Não foi possível remover %s", entry.path)

    # ------------------------------------------------------------ leitura

    def list_backups(self) -> list[BackupInfo]:
        """Backups disponíveis, do mais recente para o mais antigo."""
        result: list[BackupInfo] = []
        directory = backups_dir()
        for path in directory.glob(f"{_BACKUP_PREFIX}*.db"):
            try:
                stat = path.stat()
            except OSError:
                continue
            modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            result.append(
                BackupInfo(path=path, size=stat.st_size, modified_at=modified)
            )
        result.sort(key=lambda entry: entry.modified_at, reverse=True)
        return result

    @staticmethod
    def verify(backup_path: Path) -> bool:
        """Verifica a integridade de um arquivo de backup."""
        if not backup_path.exists():
            return False
        try:
            conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
            try:
                cursor = conn.execute("PRAGMA integrity_check")
                row = cursor.fetchone()
                return bool(row) and str(row[0]).lower() == "ok"
            finally:
                conn.close()
        except sqlite3.Error:
            logger.exception("Backup inválido: %s", backup_path)
            return False

    # ------------------------------------------------------------ restauração

    def restore(self, backup_path: Path) -> None:
        """Restaura o banco a partir de um backup (com backup de segurança).

        Ordem de segurança:
        1. verifica a integridade do backup escolhido;
        2. cria backup de segurança do banco atual;
        3. substitui o arquivo (removendo -wal/-shm obsoletos);
        4. reconecta e revalida o banco restaurado.
        """
        from ..database.connection import get_engine, init_db, reset_engine

        if not self.verify(backup_path):
            raise ValueError(
                "O arquivo de backup está corrompido ou não é um banco válido."
            )

        # 1) backup de segurança do estado atual
        safety = self.backup_now(reason="pre-restore")
        logger.info("Backup de segurança criado antes da restauração: %s", safety)

        # 2) descarta conexões ativas e substitui o arquivo
        reset_engine()
        target = db_path()
        tmp = target.with_suffix(".restore_tmp")
        shutil.copy2(backup_path, tmp)
        for suffix in ("-wal", "-shm"):
            stale = Path(str(target) + suffix)
            if stale.exists():
                stale.unlink()
        tmp.replace(target)

        # 3) reconecta e valida
        get_engine()
        init_db()
        from ..database.connection import integrity_check

        result = integrity_check()
        if result.lower() != "ok":
            raise RuntimeError(f"Banco restaurado falhou na integridade: {result}")

        log_action(
            AuditAction.RESTORE,
            entity_type="database",
            details={"from": backup_path.name, "safety_backup": safety.name},
        )
        logger.info("Banco restaurado a partir de %s", backup_path.name)

    # ------------------------------------------------------------ automático

    def maybe_auto_backup(self) -> Path | None:
        """Executa backup automático se habilitado e vencido (na saída)."""
        settings = SettingsService()
        if not settings.get("auto_backup_enabled", False):
            return None

        last_raw = settings.get("last_backup_at")
        interval_days = int(settings.get("auto_backup_interval_days", 7) or 7)
        if last_raw:
            try:
                last = datetime.fromisoformat(str(last_raw))
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - last < timedelta(days=interval_days):
                    return None
            except ValueError:
                logger.warning("last_backup_at inválido: %r", last_raw)

        return self.backup_now(reason="auto")

    @staticmethod
    def format_size(size: int) -> str:
        if size >= 1_048_576:
            return f"{size / 1_048_576:.1f} MB"
        if size >= 1024:
            return f"{size / 1024:.1f} KB"
        return f"{size} B"
