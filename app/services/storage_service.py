"""Serviço de armazenamento: CDs e discos rígidos (HDs).

- CRUD com validação (identificador obrigatório e único);
- contagem de músicas vinculadas a cada CD/HD;
- exclusão só desvincula as músicas (SET NULL) — nunca as exclui;
- favoritos e auditoria em todas as operações.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database.connection import norm_lower, session_scope
from ..database.models import (
    Album,
    AuditAction,
    CD,
    CdCondition,
    DriveType,
    HardDrive,
    Song,
)
from .audit_service import log_action

logger = logging.getLogger(__name__)

# (valor, rótulo) para os combos da interface
CD_CONDITIONS: list[tuple[str, str]] = [
    (CdCondition.NEW.value, "Novo"),
    (CdCondition.GOOD.value, "Bom"),
    (CdCondition.FAIR.value, "Regular"),
    (CdCondition.POOR.value, "Ruim"),
    (CdCondition.DAMAGED.value, "Danificado"),
]

DRIVE_TYPES: list[tuple[str, str]] = [
    (DriveType.HDD.value, "HD interno"),
    (DriveType.SSD.value, "SSD"),
    (DriveType.EXTERNAL.value, "Externo"),
]


class ValidationError(ValueError):
    """Erro de validação com mensagem amigável."""


@dataclass(frozen=True)
class CdCard:
    """Linha da visão de CDs."""

    id: int
    identifier: str
    name: str | None
    artist_name: str | None
    year: int | None
    track_count: int | None
    location: str | None
    shelf: str | None
    drawer: str | None
    condition: str | None
    favorite: bool
    song_count: int


@dataclass(frozen=True)
class DriveCard:
    """Linha da visão de HDs."""

    id: int
    identifier: str
    name: str
    brand: str | None
    capacity_gb: int | None
    type: str | None
    location: str | None
    favorite: bool
    song_count: int


class StorageService:
    """CRUD de CDs e HDs."""

    # ------------------------------------------------------------ consultas

    def cd_cards(self, text: str = "") -> list[CdCard]:
        song_counts = (
            select(Song.cd_id.label("cid"), func.count(Song.id).label("cnt"))
            .where(Song.cd_id.is_not(None))
            .group_by(Song.cd_id)
            .subquery()
        )
        stmt = (
            select(
                CD, Artist.name, func.coalesce(song_counts.c.cnt, 0)
            )
            .outerjoin(Artist, CD.artist_id == Artist.id)
            .outerjoin(song_counts, song_counts.c.cid == CD.id)
        )
        if text and text.strip():
            from ..database.connection import norm_lower as _nl

            needle = f"%{_nl(text)}%"
            stmt = stmt.where(
                or_(
                    func.normlower(CD.identifier).like(needle),
                    func.normlower(CD.name).like(needle),
                    func.normlower(CD.location).like(needle),
                    func.normlower(CD.shelf).like(needle),
                    func.normlower(CD.drawer).like(needle),
                    func.normlower(CD.box).like(needle),
                    func.normlower(Artist.name).like(needle),
                )
            )
        stmt = stmt.order_by(CD.identifier)
        with session_scope() as session:
            return [
                CdCard(
                    id=cd.id,
                    identifier=cd.identifier,
                    name=cd.name,
                    artist_name=artist_name,
                    year=cd.year,
                    track_count=cd.track_count,
                    location=cd.location,
                    shelf=cd.shelf,
                    drawer=cd.drawer,
                    condition=cd.condition,
                    favorite=bool(cd.favorite),
                    song_count=int(total),
                )
                for cd, artist_name, total in session.execute(stmt)
            ]

    def drive_cards(self, text: str = "") -> list[DriveCard]:
        song_counts = (
            select(
                Song.hard_drive_id.label("hid"),
                func.count(Song.id).label("cnt"),
            )
            .where(Song.hard_drive_id.is_not(None))
            .group_by(Song.hard_drive_id)
            .subquery()
        )
        stmt = select(
            HardDrive, func.coalesce(song_counts.c.cnt, 0)
        ).outerjoin(song_counts, song_counts.c.hid == HardDrive.id)
        if text and text.strip():
            needle = f"%{norm_lower(text)}%"
            stmt = stmt.where(
                or_(
                    func.normlower(HardDrive.identifier).like(needle),
                    func.normlower(HardDrive.name).like(needle),
                    func.normlower(HardDrive.brand).like(needle),
                    func.normlower(HardDrive.location).like(needle),
                    func.normlower(HardDrive.description).like(needle),
                )
            )
        stmt = stmt.order_by(HardDrive.name)
        with session_scope() as session:
            return [
                DriveCard(
                    id=drive.id,
                    identifier=drive.identifier,
                    name=drive.name,
                    brand=drive.brand,
                    capacity_gb=drive.capacity_gb,
                    type=drive.type,
                    location=drive.location,
                    favorite=bool(drive.favorite),
                    song_count=int(total),
                )
                for drive, total in session.execute(stmt)
            ]

    # ------------------------------------------------------------ CDs

    def create_cd(self, data: dict) -> int:
        identifier = str(data.get("identifier") or "").strip()
        if not identifier:
            raise ValidationError("O identificador do CD é obrigatório.")
        with session_scope() as session:
            if self._find_cd(session, identifier) is not None:
                raise ValidationError(f"Já existe um CD com o identificador “{identifier}”.")
            artist_id = self._artist_id(session, data.get("artist_name"))
            cd = CD(
                identifier=identifier,
                name=str(data.get("name") or "").strip() or None,
                artist_id=artist_id,
                year=data.get("year") or None,
                track_count=data.get("track_count") or None,
                location=str(data.get("location") or "").strip() or None,
                shelf=str(data.get("shelf") or "").strip() or None,
                drawer=str(data.get("drawer") or "").strip() or None,
                box=str(data.get("box") or "").strip() or None,
                condition=data.get("condition") or None,
                notes=str(data.get("notes") or "").strip() or None,
            )
            session.add(cd)
            session.flush()
            cd_id = cd.id
        log_action(AuditAction.INSERT, "cd", cd_id,
                   details={"identifier": identifier})
        return cd_id

    def update_cd(self, cd_id: int, data: dict) -> None:
        with session_scope() as session:
            cd = session.get(CD, cd_id)
            if cd is None:
                raise ValidationError("CD não encontrado.")
            identifier = str(data.get("identifier") or "").strip()
            if not identifier:
                raise ValidationError("O identificador do CD é obrigatório.")
            other = self._find_cd(session, identifier)
            if other is not None and other.id != cd_id:
                raise ValidationError(
                    f"Já existe um CD com o identificador “{identifier}”."
                )
            cd.identifier = identifier
            cd.name = str(data.get("name") or "").strip() or None
            if "artist_name" in data:
                cd.artist_id = self._artist_id(session, data.get("artist_name"))
            cd.year = data.get("year") or None
            cd.track_count = data.get("track_count") or None
            cd.location = str(data.get("location") or "").strip() or None
            cd.shelf = str(data.get("shelf") or "").strip() or None
            cd.drawer = str(data.get("drawer") or "").strip() or None
            cd.box = str(data.get("box") or "").strip() or None
            cd.condition = data.get("condition") or None
            cd.notes = str(data.get("notes") or "").strip() or None
        log_action(AuditAction.UPDATE, "cd", cd_id,
                   details={"identifier": identifier})

    def delete_cd(self, cd_id: int) -> int:
        """Exclui o CD; músicas/álbuns apenas perdem o vínculo."""
        with session_scope() as session:
            cd = session.get(CD, cd_id)
            if cd is None:
                return 0
            identifier = cd.identifier
            linked = session.scalar(
                select(func.count(Song.id)).where(Song.cd_id == cd_id)
            ) or 0
            session.delete(cd)
        log_action(AuditAction.DELETE, "cd", cd_id,
                   details={"identifier": identifier, "songs_unlinked": linked})
        return linked

    def set_cd_favorite(self, cd_id: int, favorite: bool) -> None:
        from ..database.models import utcnow

        with session_scope() as session:
            cd = session.get(CD, cd_id)
            if cd is not None:
                cd.favorite = favorite
                cd.favorited_at = utcnow() if favorite else None

    # ------------------------------------------------------------ HDs

    def create_drive(self, data: dict) -> int:
        identifier = str(data.get("identifier") or "").strip()
        name = str(data.get("name") or "").strip()
        if not identifier:
            raise ValidationError("O identificador do HD é obrigatório.")
        if not name:
            raise ValidationError("O nome do HD é obrigatório.")
        with session_scope() as session:
            if self._find_drive(session, identifier) is not None:
                raise ValidationError(
                    f"Já existe um HD com o identificador “{identifier}”."
                )
            drive = HardDrive(
                identifier=identifier,
                name=name,
                brand=str(data.get("brand") or "").strip() or None,
                capacity_gb=data.get("capacity_gb") or None,
                type=data.get("type") or None,
                location=str(data.get("location") or "").strip() or None,
                description=str(data.get("description") or "").strip() or None,
                notes=str(data.get("notes") or "").strip() or None,
            )
            session.add(drive)
            session.flush()
            drive_id = drive.id
        log_action(AuditAction.INSERT, "hard_drive", drive_id,
                   details={"identifier": identifier})
        return drive_id

    def update_drive(self, drive_id: int, data: dict) -> None:
        with session_scope() as session:
            drive = session.get(HardDrive, drive_id)
            if drive is None:
                raise ValidationError("HD não encontrado.")
            identifier = str(data.get("identifier") or "").strip()
            name = str(data.get("name") or "").strip()
            if not identifier:
                raise ValidationError("O identificador do HD é obrigatório.")
            if not name:
                raise ValidationError("O nome do HD é obrigatório.")
            other = self._find_drive(session, identifier)
            if other is not None and other.id != drive_id:
                raise ValidationError(
                    f"Já existe um HD com o identificador “{identifier}”."
                )
            drive.identifier = identifier
            drive.name = name
            drive.brand = str(data.get("brand") or "").strip() or None
            drive.capacity_gb = data.get("capacity_gb") or None
            drive.type = data.get("type") or None
            drive.location = str(data.get("location") or "").strip() or None
            drive.description = str(data.get("description") or "").strip() or None
            drive.notes = str(data.get("notes") or "").strip() or None
        log_action(AuditAction.UPDATE, "hard_drive", drive_id,
                   details={"identifier": identifier})

    def delete_drive(self, drive_id: int) -> int:
        """Exclui o HD; músicas apenas perdem o vínculo (SET NULL)."""
        with session_scope() as session:
            drive = session.get(HardDrive, drive_id)
            if drive is None:
                return 0
            identifier = drive.identifier
            linked = session.scalar(
                select(func.count(Song.id)).where(Song.hard_drive_id == drive_id)
            ) or 0
            session.delete(drive)
        log_action(AuditAction.DELETE, "hard_drive", drive_id,
                   details={"identifier": identifier, "songs_unlinked": linked})
        return linked

    def set_drive_favorite(self, drive_id: int, favorite: bool) -> None:
        from ..database.models import utcnow

        with session_scope() as session:
            drive = session.get(HardDrive, drive_id)
            if drive is not None:
                drive.favorite = favorite
                drive.favorited_at = utcnow() if favorite else None

    # ------------------------------------------------------------ apoio

    @staticmethod
    def _find_cd(session: Session, identifier: str) -> CD | None:
        return session.scalars(
            select(CD).where(
                func.normlower(CD.identifier) == norm_lower(identifier)
            )
        ).first()

    @staticmethod
    def _find_drive(session: Session, identifier: str) -> HardDrive | None:
        return session.scalars(
            select(HardDrive).where(
                func.normlower(HardDrive.identifier) == norm_lower(identifier)
            )
        ).first()

    @staticmethod
    def _artist_id(session: Session, artist_name) -> int | None:  # noqa: ANN001
        """Resolve o artista (cria se não existir); None se vazio."""
        name = str(artist_name or "").strip()
        if not name:
            return None
        from .music_service import MusicService

        return MusicService.get_or_create_artist(session, name).id
