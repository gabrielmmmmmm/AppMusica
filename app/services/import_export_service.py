"""Importação e exportação da biblioteca (CSV e Excel).

Export:
- ``export_csv``/``export_excel`` gravam as músicas conforme os filtros
  atuais da página (lotes de 500 para coleções grandes).

Import:
- ``parse_file`` detecta CSV (``;`` ou ``,``, UTF-8/Latin-1) ou Excel e
  devolve linhas brutas com o número da linha original;
- ``validate_rows`` valida cada linha sem gravar nada (dry-run) e devolve
  quais linhas são aplicáveis e quais têm erro (com o motivo);
- ``import_rows`` grava apenas as linhas válidas, usando o
  ``MusicService`` (artista/álbum/gênero são criados se não existirem).

Nunca importa meia linha: a validação é por linha e as inválidas são
reportadas ao usuário (nada silencioso).
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# colunas do arquivo de exportação (ordem fixa)
EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("title", "Título"),
    ("artist_name", "Artista"),
    ("album_title", "Álbum"),
    ("genre_name", "Gênero"),
    ("year", "Ano"),
    ("track_number", "Faixa"),
    ("duration_seconds", "Duração (s)"),
    ("format", "Formato"),
    ("bitrate", "Bitrate"),
    ("media_type", "Mídia"),
    ("cd_identifier", "CD"),
    ("hard_drive_name", "HD"),
    ("composer", "Compositor"),
    ("file_path", "Arquivo"),
    ("physical_location", "Local físico"),
    ("notes", "Notas"),
    ("favorite", "Favorito"),
]

# apelidos de cabeçalho (normalizados) → chave canônica
HEADER_ALIASES: dict[str, str] = {
    "titulo": "title", "title": "title",
    "artista": "artist_name", "artist": "artist_name",
    "album": "album_title", "albumtitulo": "album_title",
    "genero": "genre_name", "genre": "genre_name",
    "ano": "year", "year": "year", "lancamento": "year",
    "faixa": "track_number", "track": "track_number",
    "tracknumber": "track_number", "numerodafaixa": "track_number",
    "duracao": "duration_seconds", "duration": "duration_seconds",
    "duracaosegundos": "duration_seconds",
    "formato": "format", "format": "format",
    "bitrate": "bitrate", "midia": "media_type", "media": "media_type",
    "mediatype": "media_type",
    "cd": "cd_identifier", "identificadorcd": "cd_identifier",
    "hd": "hard_drive_name", "harddrive": "hard_drive_name",
    "compositor": "composer", "composer": "composer",
    "arquivo": "file_path", "file": "file_path", "filepath": "file_path",
    "caminho": "file_path",
    "local": "physical_location", "localfisico": "physical_location",
    "location": "physical_location",
    "notas": "notes", "notes": "notes", "observacao": "notes",
    "favorito": "favorite", "favorite": "favorite",
}

INT_FIELDS = ("year", "track_number", "duration_seconds", "bitrate")
TEXT_FIELDS = (
    "title", "artist_name", "album_title", "genre_name", "format",
    "media_type", "cd_identifier", "hard_drive_name", "composer",
    "file_path", "physical_location", "notes",
)


@dataclass
class ImportRow:
    """Uma linha do arquivo: dados brutos + erro de leitura (se houver)."""

    line: int
    data: dict = field(default_factory=dict)
    error: str = ""


@dataclass
class ImportPreview:
    """Resultado da validação (dry-run) antes de gravar."""

    rows: list[ImportRow] = field(default_factory=list)

    @property
    def valid(self) -> list[ImportRow]:
        return [r for r in self.rows if not r.error]

    @property
    def invalid(self) -> list[ImportRow]:
        return [r for r in self.rows if r.error]


class ImportExportService:
    """Exporta a biblioteca e importa arquivos CSV/Excel."""

    # ------------------------------------------------------------ export

    def export_csv(self, path: str | Path, rows: list[dict]) -> int:
        """Grava as linhas em CSV (UTF-8 com BOM, separador ``;``)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow([header for _key, header in EXPORT_COLUMNS])
            for row in rows:
                writer.writerow([self._cell(row, key)
                                 for key, _header in EXPORT_COLUMNS])
        return len(rows)

    def export_excel(self, path: str | Path, rows: list[dict]) -> int:
        """Grava as linhas em .xlsx com cabeçalho em negrito."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Músicas"
        sheet.append([header for _key, header in EXPORT_COLUMNS])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append([self._cell(row, key)
                          for key, _header in EXPORT_COLUMNS])
        for index, (_key, header) in enumerate(EXPORT_COLUMNS, start=1):
            width = max(12, min(40, len(header) + 6))
            sheet.column_dimensions[
                sheet.cell(row=1, column=index).column_letter
            ].width = width
        workbook.save(target)
        return len(rows)

    @staticmethod
    def _cell(row: dict, key: str):
        value = row.get(key)
        if value is None:
            return ""
        if key == "favorite":
            return "Sim" if value else "Não"
        return value

    def collect(self, filters=None, batch: int = 500) -> list[dict]:
        """Reúne todas as músicas conforme os filtros (lotes de 500)."""
        from dataclasses import asdict, replace

        from ..database.connection import session_scope
        from ..repositories.song_repository import SongFilters, SongRepository

        base = filters or SongFilters()
        rows: list[dict] = []
        with session_scope() as session:
            repo = SongRepository(session)
            total = repo.count(base)
            offset = 0
            while offset < total:
                page = repo.page(replace(base, offset=offset, limit=batch))
                if not page:
                    break
                rows.extend(asdict(row) for row in page)
                offset += len(page)
        return rows

    # ------------------------------------------------------------ import

    def parse_file(self, path: str | Path) -> list[ImportRow]:
        """Lê CSV ou Excel e devolve as linhas brutas (com número)."""
        target = Path(path)
        suffix = target.suffix.lower()
        if suffix in (".xlsx", ".xlsm"):
            return self._parse_excel(target)
        return self._parse_csv(target)

    def _parse_csv(self, path: Path) -> list[ImportRow]:
        text = self._read_text(path)
        if text is None:
            return [ImportRow(line=0, error="Não foi possível ler o arquivo.")]
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.reader(text.splitlines(), dialect)
        rows: list[ImportRow] = []
        headers: list[str] | None = None
        for index, values in enumerate(reader, start=1):
            if not any(str(v).strip() for v in values):
                continue
            if headers is None:
                headers = [self._normalize_header(v) for v in values]
                continue
            data = {}
            for key, value in zip(headers, values):
                canonical = HEADER_ALIASES.get(key)
                if canonical:
                    data[canonical] = str(value).strip()
            rows.append(ImportRow(line=index, data=data))
        if headers is None:
            return [ImportRow(line=0, error="O arquivo não tem cabeçalho.")]
        return rows

    def _parse_excel(self, path: Path) -> list[ImportRow]:
        try:
            from openpyxl import load_workbook
        except ImportError:  # pragma: no cover — openpyxl é dependência fixa
            return [ImportRow(line=0,
                              error="openpyxl indisponível para ler Excel.")]
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Falha ao abrir planilha")
            return [ImportRow(line=0, error=f"Planilha inválida: {exc}")]
        sheet = workbook.active
        rows: list[ImportRow] = []
        headers: list[str] | None = None
        for index, values in enumerate(sheet.iter_rows(values_only=True),
                                      start=1):
            cells = ["" if v is None else str(v) for v in values]
            if not any(c.strip() for c in cells):
                continue
            if headers is None:
                headers = [self._normalize_header(c) for c in cells]
                continue
            data = {}
            for key, value in zip(headers, cells):
                canonical = HEADER_ALIASES.get(key)
                if canonical:
                    data[canonical] = str(value).strip()
            rows.append(ImportRow(line=index, data=data))
        workbook.close()
        if headers is None:
            return [ImportRow(line=0, error="O arquivo não tem cabeçalho.")]
        return rows

    @staticmethod
    def _read_text(path: Path) -> str | None:
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return None

    @staticmethod
    def _normalize_header(value: str) -> str:
        import unicodedata

        text = unicodedata.normalize("NFKD", str(value or ""))
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        return "".join(ch for ch in text.lower() if ch.isalnum())

    # ------------------------------------------------------------ validação

    def validate_rows(self, rows: list[ImportRow]) -> ImportPreview:
        """Valida cada linha sem gravar (dry-run)."""
        for row in rows:
            if row.error:
                continue
            row.error = self._validate_row(row.data)
        return ImportPreview(rows=rows)

    @staticmethod
    def _validate_row(data: dict) -> str:
        if not data:
            return "Linha sem dados reconhecidos."
        title = str(data.get("title") or "").strip()
        if not title:
            return "Título vazio."
        artist = str(data.get("artist_name") or "").strip()
        if not artist:
            return "Artista vazio."
        for key in INT_FIELDS:
            value = str(data.get(key) or "").strip()
            if not value:
                data[key] = None
                continue
            try:
                data[key] = int(float(value.replace(",", ".")))
            except ValueError:
                names = {"year": "Ano", "track_number": "Faixa",
                         "duration_seconds": "Duração", "bitrate": "Bitrate"}
                return f"{names[key]} inválido: {value!r}."
        for key in TEXT_FIELDS:
            data[key] = str(data.get(key) or "").strip() or None
        media = str(data.get("media_type") or "").strip().upper()
        if media in ("", "DIGITAL"):
            data["media_type"] = "DIGITAL"
        elif media in ("FISICO", "FÍSICO", "PHYSICAL", "CD"):
            data["media_type"] = "PHYSICAL"
        else:
            return f"Mídia inválida: {media!r}."
        favorite = str(data.get("favorite") or "").strip().lower()
        data["favorite"] = favorite in ("sim", "true", "1", "yes", "x")
        return ""

    # ------------------------------------------------------------ gravação

    def import_rows(self, rows: list[ImportRow]) -> dict:
        """Grava as linhas válidas; retorna contagem de sucesso/falhas.

        Artistas, álbuns e gêneros são criados pelo ``MusicService``.
        CD/HD só são vinculados se já existirem (nada de inventar
        entidades de armazenamento a partir de um arquivo).
        """
        from .music_service import MusicService, ValidationError

        service = MusicService()
        imported = 0
        failed: list[tuple[int, str]] = []
        for row in rows:
            if row.error:
                failed.append((row.line, row.error))
                continue
            payload = {key: row.data.get(key) for key in TEXT_FIELDS + INT_FIELDS}
            payload["media_type"] = row.data.get("media_type") or "DIGITAL"
            # vincula somente se o CD/HD já existir na coleção
            payload["cd_id"] = self._find_cd(
                payload.pop("cd_identifier", None)
            )
            payload["hard_drive_id"] = self._find_drive(
                payload.pop("hard_drive_name", None)
            )
            try:
                service.create_song(payload)
                imported += 1
            except ValidationError as exc:
                failed.append((row.line, str(exc)))
            except Exception:  # noqa: BLE001
                logger.exception("Falha na linha %s", row.line)
                failed.append((row.line, "Erro inesperado ao gravar."))
        return {"imported": imported, "failed": failed}

    @staticmethod
    def _find_cd(identifier: str | None) -> int | None:
        if not str(identifier or "").strip():
            return None
        from sqlalchemy import select

        from ..database.connection import session_scope
        from ..database.models import CD

        with session_scope() as session:
            return session.scalar(
                select(CD.id).where(CD.identifier == str(identifier).strip())
            )

    @staticmethod
    def _find_drive(name: str | None) -> int | None:
        if not str(name or "").strip():
            return None
        from sqlalchemy import select

        from ..database.connection import session_scope
        from ..database.models import HardDrive

        with session_scope() as session:
            return session.scalar(
                select(HardDrive.id).where(HardDrive.name == str(name).strip())
            )
