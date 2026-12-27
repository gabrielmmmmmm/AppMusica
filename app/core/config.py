"""Constantes globais do aplicativo.

Este módulo não depende de Qt nem do banco de dados; pode ser importado
por qualquer camada (UI, serviços, testes) sem efeitos colaterais.
"""

from __future__ import annotations

APP_NAME = "Music Collection Manager"
APP_SLUG = "MusicCollectionManager"
ORG_NAME = "MusicCollectionManager"
APP_VERSION = "1.0.0"
APP_ID = "com.musiccollection.manager"

# Nomes de arquivo/diretório dentro do diretório de dados do usuário
DB_FILE_NAME = "music_collection.db"
COVERS_DIR_NAME = "covers"
BACKUPS_DIR_NAME = "backups"
CACHE_DIR_NAME = "cache"
LOGS_DIR_NAME = "logs"
ALBUM_COVERS_SUBDIR = "albums"
ARTIST_PHOTOS_SUBDIR = "artists"

# Limites de imagens baixadas da internet (normalização com Pillow)
COVER_MAX_SIZE = 1000          # lado máximo em pixels
COVER_JPEG_QUALITY = 85        # qualidade do JPEG normalizado
COVER_THUMB_SIZE = 300         # miniaturas para listagens

# Limites de paginação da biblioteca
PAGE_SIZE_DEFAULT = 100
PAGE_SIZE_CHOICES = (50, 100, 200, 500)

# Configuração do usuário (valores padrão; podem ser sobrescritos em settings)
DEFAULT_SETTINGS: dict[str, object] = {
    "theme": "dark",                       # dark | light
    "auto_enrich": True,                   # enriquecer ao cadastrar álbum/artista
    "enrich_overwrite_manual": False,      # sobrescrever dados manuais automaticamente
    "cover_quality": "high",               # high | medium | low
    "auto_backup_enabled": False,
    "auto_backup_interval_days": 7,
    "page_size": PAGE_SIZE_DEFAULT,
    "musicbrainz_enabled": True,
    "wikipedia_enabled": True,
}

# User-Agent identificando o aplicativo nas APIs externas (exigido pelo MusicBrainz)
HTTP_USER_AGENT = f"{APP_SLUG}/{APP_VERSION} ( https://github.com/music-collection-manager )"
