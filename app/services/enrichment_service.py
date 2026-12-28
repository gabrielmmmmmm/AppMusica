"""Serviço de enriquecimento online de álbuns e artistas.

Fluxo:
1. ``propose_album``/``propose_artist`` leem o registro, consultam as
   APIs (com cache local) e devolvem uma **proposta** com os campos
   sugeridos — nada é gravado ainda;
2. cada campo traz o valor atual, o sugerido, a fonte e a URL de origem;
3. ``apply`` grava somente os campos que o usuário marcou (autorização)
   e registra a auditoria.

Garantias:
- dados manuais nunca são sobrescritos sem autorização explícita;
- falha de rede vira ``EnrichmentError`` (nenhum dado inventado);
- fontes podem ser desligadas nas Configurações (MusicBrainz/Wikipédia).
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

from ..database.connection import session_scope
from ..database.models import Album, Artist, AuditAction, utcnow
from .audit_service import log_action
from .enrichment.cache import EnrichmentCache
from .enrichment.clients import (
    CoverArtClient,
    EnrichmentError,
    MusicBrainzClient,
    WikipediaClient,
)
from .settings_service import SettingsService

logger = logging.getLogger(__name__)

# ISO 3166-1 alfa-2 → nome amigável (só códigos que aparecem em discografia)
COUNTRY_NAMES: dict[str, str] = {
    "AR": "Argentina", "AT": "Áustria", "AU": "Austrália", "BE": "Bélgica",
    "BO": "Bolívia", "BR": "Brasil", "CA": "Canadá", "CH": "Suíça",
    "CL": "Chile", "CN": "China", "CO": "Colômbia", "CU": "Cuba",
    "CZ": "República Tcheca", "DE": "Alemanha", "DK": "Dinamarca",
    "DO": "República Dominicana", "EC": "Equador", "ES": "Espanha",
    "FI": "Finlândia", "FR": "França", "GB": "Reino Unido", "GR": "Grécia",
    "GT": "Guatemala", "IN": "Índia", "IE": "Irlanda", "IT": "Itália",
    "JP": "Japão", "KR": "Coreia do Sul", "MX": "México", "NL": "Holanda",
    "NG": "Nigéria", "NO": "Noruega", "NZ": "Nova Zelândia", "PE": "Peru",
    "PL": "Polônia", "PT": "Portugal", "PY": "Paraguai", "RU": "Rússia",
    "SE": "Suécia", "TR": "Turquia", "US": "Estados Unidos",
    "UY": "Uruguai", "VE": "Venezuela",
}

# campos graváveis por entidade (whitelist — nunca outros atributos)
ALBUM_FIELDS = ("release_year", "label", "description", "cover_path",
                "external_ids")
ARTIST_FIELDS = ("country", "formation_year", "biography", "photo_path",
                 "external_ids")

SOURCE_MB = "MusicBrainz"
SOURCE_CAA = "Cover Art Archive"
SOURCE_WIKI = "Wikipédia"


@dataclass
class FieldProposal:
    """Sugestão de um campo (para exibição e autorização do usuário)."""

    key: str
    label: str
    current: str
    suggested: str
    source: str
    source_url: str | None = None
    selected: bool = False
    # dados auxiliares não exibidos (ex.: URL da imagem a baixar)
    extra: dict = field(default_factory=dict, repr=False)

    @property
    def is_new(self) -> bool:
        """True quando o campo está vazio na coleção."""
        return not str(self.current or "").strip()


@dataclass
class EnrichmentProposal:
    """Conjunto de sugestões para um registro."""

    entity: str          # "album" | "artist"
    entity_id: int
    entity_title: str
    fields: list[FieldProposal] = field(default_factory=list)

    @property
    def has_fields(self) -> bool:
        return bool(self.fields)

    def selected_values(self) -> dict:
        """Valores dos campos marcados pelo usuário (autorização)."""
        values: dict = {}
        for item in self.fields:
            if not item.selected:
                continue
            if item.key == "external_ids":
                values.setdefault("external_ids", {})[item.label] = item.suggested
            else:
                values[item.key] = item.suggested
        return values


class EnrichmentService:
    """Propõe e aplica dados de MusicBrainz/Cover Art/Wikipédia."""

    def __init__(self, cache: EnrichmentCache | None = None,
                 musicbrainz: MusicBrainzClient | None = None,
                 coverart: CoverArtClient | None = None,
                 wikipedia: WikipediaClient | None = None,
                 settings: SettingsService | None = None):
        self.cache = cache if cache is not None else EnrichmentCache()
        self.settings = settings if settings is not None else SettingsService()
        self.musicbrainz = musicbrainz or MusicBrainzClient(cache=self.cache)
        self.coverart = coverart or CoverArtClient(cache=self.cache)
        self.wikipedia = wikipedia or WikipediaClient(cache=self.cache)

    # ------------------------------------------------------------ consultas

    def _enabled(self, key: str) -> bool:
        return bool(self.settings.get(key, True))

    def propose_album(self, album_id: int) -> EnrichmentProposal:
        """Sugestões para um álbum (ano, gravadora, capa, MBID)."""
        with session_scope() as session:
            album = session.get(Album, album_id)
            if album is None:
                return EnrichmentProposal("album", album_id, "—")
            title = album.title
            artist_name = album.artist.name if album.artist else ""
            current = {
                "release_year": album.release_year,
                "label": album.label,
                "description": album.description,
                "cover_path": album.cover_path,
                "external_ids": dict(album.external_ids or {}),
            }

        proposal = EnrichmentProposal(
            "album", album_id, f"{title} — {artist_name}".strip(" —")
        )
        if not self._enabled("musicbrainz_enabled"):
            return proposal

        mbid = str(current["external_ids"].get("musicbrainz") or "")
        release_url = None
        try:
            if not mbid:
                candidates = self.musicbrainz.search_releases(title, artist_name)
                if candidates:
                    best = candidates[0]
                    mbid = str(best.get("id") or "")
                    release_url = f"https://musicbrainz.org/release/{mbid}"
            release = self.musicbrainz.release(mbid) if mbid else {}
        except EnrichmentError:
            raise
        release_url = release_url or (
            f"https://musicbrainz.org/release/{mbid}" if mbid else None
        )

        if release:
            date = str(release.get("date") or "")
            year = int(date[:4]) if re.match(r"^\d{4}", date) else None
            labels = release.get("label-info") or []
            label_name = None
            if labels and isinstance(labels[0], dict):
                label_name = (labels[0].get("label") or {}).get("name")
            self._add_field(
                proposal, current, "release_year", "Ano de lançamento",
                year, SOURCE_MB, release_url,
            )
            self._add_field(
                proposal, current, "label", "Gravadora",
                label_name, SOURCE_MB, release_url,
            )

        if mbid and str(current["external_ids"].get("musicbrainz") or "") != mbid:
            item = FieldProposal(
                key="external_ids",
                label="musicbrainz",
                current=str(current["external_ids"].get("musicbrainz") or ""),
                suggested=mbid,
                source=SOURCE_MB,
                source_url=release_url,
                selected=True,
            )
            proposal.fields.append(item)

        # capa (só quando ainda não há imagem)
        if mbid and not str(current["cover_path"] or "").strip():
            image_url = self.coverart.front_image_url(mbid)
            if image_url:
                proposal.fields.append(
                    FieldProposal(
                        key="cover_path",
                        label="Capa do álbum",
                        current="",
                        suggested="baixar capa",
                        source=SOURCE_CAA,
                        source_url=image_url,
                        selected=True,
                        extra={"image_url": image_url,
                               "filename": f"album_{album_id}.jpg"},
                    )
                )
        return proposal

    def propose_artist(self, artist_id: int) -> EnrichmentProposal:
        """Sugestões para um artista (país, formação, biografia, foto)."""
        with session_scope() as session:
            artist = session.get(Artist, artist_id)
            if artist is None:
                return EnrichmentProposal("artist", artist_id, "—")
            name = artist.name
            current = {
                "country": artist.country,
                "formation_year": artist.formation_year,
                "biography": artist.biography,
                "photo_path": artist.photo_path,
                "external_ids": dict(artist.external_ids or {}),
            }

        proposal = EnrichmentProposal("artist", artist_id, name)
        if not self._enabled("musicbrainz_enabled") and not self._enabled(
            "wikipedia_enabled"
        ):
            return proposal

        mbid = str(current["external_ids"].get("musicbrainz") or "")
        artist_url = None
        if self._enabled("musicbrainz_enabled"):
            # a busca é cacheada; usada tanto para achar o MBID quanto
            # para país/ano de formação (vêm na resposta)
            candidates = self.musicbrainz.search_artists(name)
            info = next(
                (c for c in candidates if str(c.get("id") or "") == mbid),
                None,
            )
            if info is None and candidates:
                info = candidates[0]
                mbid = str(info.get("id") or "")
            if mbid:
                artist_url = f"https://musicbrainz.org/artist/{mbid}"
                country = COUNTRY_NAMES.get(str((info or {}).get("country") or ""))
                if country:
                    self._add_field(
                        proposal, current, "country", "País",
                        country, SOURCE_MB, artist_url,
                    )
                span = (info or {}).get("life-span") or {}
                begin = str(span.get("begin") or "")
                if re.match(r"^\d{4}", begin):
                    self._add_field(
                        proposal, current, "formation_year",
                        "Ano de formação", int(begin[:4]),
                        SOURCE_MB, artist_url,
                    )
                if str(current["external_ids"].get("musicbrainz") or "") != mbid:
                    proposal.fields.append(
                        FieldProposal(
                            key="external_ids",
                            label="musicbrainz",
                            current=str(
                                current["external_ids"].get("musicbrainz") or ""
                            ),
                            suggested=mbid,
                            source=SOURCE_MB,
                            source_url=artist_url,
                            selected=True,
                        )
                    )

        # biografia e foto pela Wikipédia
        if self._enabled("wikipedia_enabled"):
            try:
                summary = self.wikipedia.summary(name)
            except EnrichmentError:
                raise
            if summary:
                wiki_url = summary.get("url")
                if not str(current["biography"] or "").strip():
                    proposal.fields.append(
                        FieldProposal(
                            key="biography",
                            label="Biografia",
                            current="",
                            suggested=summary.get("extract") or "",
                            source=SOURCE_WIKI,
                            source_url=wiki_url,
                            selected=True,
                        )
                    )
                thumbnail = summary.get("thumbnail")
                if thumbnail and not str(current["photo_path"] or "").strip():
                    proposal.fields.append(
                        FieldProposal(
                            key="photo_path",
                            label="Foto do artista",
                            current="",
                            suggested="baixar foto",
                            source=SOURCE_WIKI,
                            source_url=thumbnail,
                            selected=True,
                            extra={"image_url": thumbnail,
                                   "filename": f"artist_{artist_id}.jpg"},
                        )
                    )
        return proposal

    # ------------------------------------------------------------ aplicação

    def apply(self, proposal: EnrichmentProposal,
              values: dict) -> int:
        """Grava os campos autorizados pelo usuário; retorna quantos mudou."""
        if not values:
            return 0
        allowed = ALBUM_FIELDS if proposal.entity == "album" else ARTIST_FIELDS
        model = Album if proposal.entity == "album" else Artist

        # baixa imagens antes de abrir a transação
        prepared: dict = {}
        field_by_key = {item.key: item for item in proposal.fields}
        for key, value in values.items():
            if key not in allowed:
                continue
            item = field_by_key.get(key)
            if key in ("cover_path", "photo_path") and item is not None:
                image_url = str(item.extra.get("image_url") or "")
                if not image_url:
                    continue
                saved = self._save_image(
                    image_url,
                    is_album=(proposal.entity == "album"),
                    filename=str(item.extra.get("filename") or ""),
                )
                if not saved:
                    logger.warning("Imagem não baixada: %s", image_url)
                    continue
                prepared[key] = saved
            elif key == "external_ids":
                if isinstance(value, dict):
                    prepared.setdefault("external_ids", {}).update(value)
                elif item is not None:
                    prepared.setdefault("external_ids", {})[item.label] = value
            else:
                prepared[key] = value

        if not prepared:
            return 0

        changed = 0
        with session_scope() as session:
            entity = session.get(model, proposal.entity_id)
            if entity is None:
                return 0
            for key, value in prepared.items():
                if key == "external_ids":
                    merged = dict(getattr(entity, key, None) or {})
                    merged.update(value)
                    setattr(entity, key, merged)
                    changed += 1
                    continue
                if str(getattr(entity, key, None) or "") == str(value or ""):
                    continue
                setattr(entity, key, value)
                changed += 1
            entity.info_source = ", ".join(
                sorted({item.source for item in proposal.fields
                        if item.key in prepared})
            ) or entity.info_source
            entity.info_updated_at = utcnow()

        if changed:
            log_action(
                AuditAction.UPDATE, proposal.entity, proposal.entity_id,
                details={"fields": sorted(prepared), "enrichment": True},
            )
        return changed

    def _save_image(self, url: str, *, is_album: bool,
                    filename: str) -> str | None:
        """Baixa e valida a imagem (Pillow); salva no diretório correto."""
        from ..core.paths import album_covers_dir, artist_photos_dir

        data = self.coverart.download(url)
        if not data:
            return None
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover — Pillow é dependência fixa
            logger.warning("Pillow indisponível; imagem descartada")
            return None

        try:
            image = Image.open(io.BytesIO(data))
            image.load()
            target_dir = album_covers_dir() if is_album else artist_photos_dir()
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / (filename or "download.jpg")
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            image.save(target, format="JPEG", quality=90)
            return str(target)
        except Exception:  # noqa: BLE001
            logger.exception("Imagem inválida: %s", url)
            return None

    # ------------------------------------------------------------ apoio

    @staticmethod
    def _add_field(proposal: EnrichmentProposal, current: dict, key: str,
                   label: str, suggested, source: str,
                   source_url: str | None) -> None:
        if suggested is None or suggested == "":
            return
        current_value = current.get(key)
        if str(current_value or "") == str(suggested):
            return
        item = FieldProposal(
            key=key,
            label=label,
            current="" if current_value is None else str(current_value),
            suggested=str(suggested),
            source=source,
            source_url=source_url,
            selected=current_value in (None, ""),
        )
        proposal.fields.append(item)

    def clear_cache(self) -> int:
        """Limpa o cache local de consultas (Configurações)."""
        return self.cache.clear()
