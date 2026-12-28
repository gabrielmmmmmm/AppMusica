"""Pacote de enriquecimento online (MusicBrainz, CAA, Wikipédia)."""

from .cache import EnrichmentCache
from .clients import (
    CoverArtClient,
    EnrichmentError,
    MusicBrainzClient,
    WikipediaClient,
)

__all__ = [
    "CoverArtClient",
    "EnrichmentCache",
    "EnrichmentError",
    "MusicBrainzClient",
    "WikipediaClient",
]
