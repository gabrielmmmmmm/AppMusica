"""Clientes HTTP do enriquecimento online (MusicBrainz, CAA, Wikipedia).

Regras:
- identificação com ``HTTP_USER_AGENT`` (exigida pelo MusicBrainz);
- rate limit de 1 requisição/segundo no MusicBrainz;
- resultado em cache local (``EnrichmentCache``) antes de qualquer rede;
- falha de rede vira ``EnrichmentError`` (a UI mostra "sem conexão") —
  **nunca** inventamos dados a partir de erro;
- tudo é função pura sobre a resposta da API: o que vem da API é o que
  é proposto ao usuário.
"""

from __future__ import annotations

import logging
import time
import unicodedata

import httpx

from ...core.config import HTTP_USER_AGENT
from .cache import EnrichmentCache

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(15.0)
MUSICBRAINZ_BASE = "https://musicbrainz.org/ws/2"
COVERART_BASE = "https://coverartarchive.org/release"
WIKIPEDIA_BASE = "https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title}"
MIN_INTERVAL_SECONDS = 1.1  # limite do MusicBrainz: 1 req/s


class EnrichmentError(RuntimeError):
    """Falha de rede/API (mensagem amigável para a UI)."""


def normalize(value: str) -> str:
    """Minúsculas sem acentos — padrão das chaves de cache/busca."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.lower().split())


def _shared_client() -> httpx.Client:
    """Cliente HTTP compartilhado (keep-alive, timeout padrão)."""
    global _CLIENT
    if _CLIENT is None or _CLIENT.is_closed:
        _CLIENT = httpx.Client(
            timeout=TIMEOUT,
            headers={"User-Agent": HTTP_USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        )
    return _CLIENT


_CLIENT: httpx.Client | None = None


def close_client() -> None:
    """Fecha o cliente compartilhado (encerramento do app/testes)."""
    global _CLIENT
    if _CLIENT is not None and not _CLIENT.is_closed:
        _CLIENT.close()
    _CLIENT = None


# ------------------------------------------------------------ MusicBrainz

class MusicBrainzClient:
    """Consultas ao MusicBrainz (artistas e lançamentos)."""

    def __init__(self, cache: EnrichmentCache | None = None,
                 client: httpx.Client | None = None):
        self.cache = cache if cache is not None else EnrichmentCache()
        self._client = client
        self._last_request = 0.0

    # ------------------------------------------------------------ rede

    def _get(self, url: str, params: dict, cache_key: str) -> dict:
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        wait = MIN_INTERVAL_SECONDS - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            http = self._client or _shared_client()
            response = http.get(url, params=params)
            self._last_request = time.monotonic()
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            self._last_request = time.monotonic()
            raise EnrichmentError(
                f"Falha ao consultar o MusicBrainz: {exc}"
            ) from exc
        except ValueError as exc:
            raise EnrichmentError(
                "Resposta inválida do MusicBrainz."
            ) from exc

        if isinstance(data, dict):
            self.cache.set(cache_key, data)
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------ buscas

    def search_artists(self, name: str, limit: int = 5) -> list[dict]:
        """Candidatos de artista (``{'id','name','country',...}``)."""
        name = str(name or "").strip()
        if not name:
            return []
        data = self._get(
            f"{MUSICBRAINZ_BASE}/artist",
            {"query": f'artist:"{name}"', "fmt": "json", "limit": limit},
            f"mb:artist-search:{normalize(name)}",
        )
        results = data.get("artists") or []
        return [r for r in results if isinstance(r, dict)]

    def search_releases(self, title: str, artist: str = "",
                        limit: int = 5) -> list[dict]:
        """Candidatos de álbum (``{'id','title','date','score',...}``)."""
        title = str(title or "").strip()
        if not title:
            return []
        query = f'release:"{title}"'
        if str(artist or "").strip():
            query += f' AND artist:"{str(artist).strip()}"'
        data = self._get(
            f"{MUSICBRAINZ_BASE}/release",
            {"query": query, "fmt": "json", "limit": limit},
            f"mb:release-search:{normalize(title)}|{normalize(artist)}",
        )
        results = data.get("releases") or []
        return [r for r in results if isinstance(r, dict)]

    def release(self, mbid: str) -> dict:
        """Detalhes do lançamento (gravadora, data, faixas)."""
        mbid = str(mbid or "").strip()
        if not mbid:
            return {}
        data = self._get(
            f"{MUSICBRAINZ_BASE}/release/{mbid}",
            {"inc": "labels+recordings+artist-credits", "fmt": "json"},
            f"mb:release:{normalize(mbid)}",
        )
        return data


# ------------------------------------------------------------ Cover Art

class CoverArtClient:
    """Capas no Cover Art Archive (associadas ao MBID do MusicBrainz)."""

    def __init__(self, cache: EnrichmentCache | None = None,
                 client: httpx.Client | None = None):
        self.cache = cache if cache is not None else EnrichmentCache()
        self._client = client

    def front_image_url(self, mbid: str) -> str | None:
        """URL da capa frontal (ou ``None`` se não houver)."""
        mbid = str(mbid or "").strip()
        if not mbid:
            return None
        key = f"caa:release:{normalize(mbid)}"
        cached = self.cache.get(key)
        if cached is not None:
            return cached.get("image_url")

        try:
            http = self._client or _shared_client()
            response = http.get(f"{COVERART_BASE}/{mbid}")
            if response.status_code == 404:
                self.cache.set(key, {"image_url": None})
                return None
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise EnrichmentError(
                f"Falha ao consultar o Cover Art Archive: {exc}"
            ) from exc
        except ValueError as exc:
            raise EnrichmentError(
                "Resposta inválida do Cover Art Archive."
            ) from exc

        images = data.get("images") if isinstance(data, dict) else None
        image_url = None
        if isinstance(images, list):
            front = next(
                (img for img in images
                 if isinstance(img, dict) and img.get("front")),
                None,
            )
            candidate = front or next(
                (img for img in images if isinstance(img, dict)), None
            )
            if candidate:
                image_url = candidate.get("image")
        self.cache.set(key, {"image_url": image_url})
        return image_url

    def download(self, url: str) -> bytes | None:
        """Baixa a imagem; ``None`` em falha (sem exceção)."""
        if not url:
            return None
        try:
            http = self._client or _shared_client()
            response = http.get(url)
            response.raise_for_status()
            if response.headers.get("content-type", "").startswith("image/"):
                return response.content
        except httpx.HTTPError:
            logger.warning("Falha ao baixar imagem: %s", url)
        return None


# ------------------------------------------------------------ Wikipedia

class WikipediaClient:
    """Resumo de artigo na Wikipédia (pt por padrão)."""

    def __init__(self, cache: EnrichmentCache | None = None,
                 client: httpx.Client | None = None):
        self.cache = cache if cache is not None else EnrichmentCache()
        self._client = client

    def summary(self, title: str, lang: str = "pt") -> dict | None:
        """``{'extract','url','thumbnail'}`` ou ``None`` (sem artigo)."""
        title = str(title or "").strip()
        if not title:
            return None
        key = f"wiki:{lang}:{normalize(title)}"
        cached = self.cache.get(key)
        if cached is not None:
            return cached or None

        from urllib.parse import quote

        url = WIKIPEDIA_BASE.format(
            lang=lang, title=quote(title.replace(" ", "_"), safe="")
        )
        try:
            http = self._client or _shared_client()
            response = http.get(url)
            if response.status_code == 404:
                self.cache.set(key, {})
                return None
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise EnrichmentError(
                f"Falha ao consultar a Wikipédia: {exc}"
            ) from exc
        except ValueError as exc:
            raise EnrichmentError("Resposta inválida da Wikipédia.") from exc

        extract = (data or {}).get("extract")
        if not extract:
            self.cache.set(key, {})
            return None
        result = {
            "extract": extract,
            "url": (data.get("content_urls") or {}).get("desktop", {}).get("page"),
            "thumbnail": (data.get("thumbnail") or {}).get("source"),
        }
        self.cache.set(key, result)
        return result
