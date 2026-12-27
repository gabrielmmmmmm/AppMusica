"""Conexão e gerenciamento de sessões do SQLite.

Estratégias de confiabilidade:
- ``PRAGMA foreign_keys=ON`` em toda conexão (integridade referencial);
- ``journal_mode=WAL`` (leituras concorrentes, menos bloqueios);
- ``synchronous=NORMAL`` (equilíbrio entre segurança e desempenho);
- sessões curtas via ``session_scope()`` (transação automática);
- ``check_same_thread=False`` porque o engine é compartilhado entre
  workers (QThread) e a thread principal — cada thread usa sua própria
  sessão.
"""

from __future__ import annotations

import logging
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from ..core.paths import db_path
from .models import Base

logger = logging.getLogger(__name__)

# Revisão atual do schema — deve corresponder ao "head" em alembic/versions.
# ATUALIZAR sempre que uma nova migração for criada.
SCHEMA_REVISION = "d498b0c91b02"

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def norm_lower(value) -> str | None:
    """Minúsculas + sem acentos — padrão das buscas do aplicativo.

    O ``lower()`` nativo do SQLite só converte ASCII (Á vira Á), o que
    quebraria a busca por palavras acentuadas. Essa função é registrada
    no SQLite como ``normlower`` e usada também em Python para o padrão.
    """
    if value is None:
        return None
    text_value = unicodedata.normalize("NFKD", str(value))
    text_value = "".join(
        ch for ch in text_value if not unicodedata.combining(ch)
    )
    return text_value.lower()


def _configure_sqlite(dbapi_connection: sqlite3.Connection, _record) -> None:
    """Executado em cada nova conexão do pool."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.close()
    # função de busca sensível a acentos/case (ver ``norm_lower``)
    dbapi_connection.create_function("normlower", 1, norm_lower)


def get_engine(path: Path | None = None) -> Engine:
    """Retorna (criando uma única vez) o engine compartilhado."""
    global _engine, _SessionFactory
    if _engine is None:
        database_path = path or db_path()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(
            f"sqlite:///{database_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
            pool_pre_ping=True,
            future=True,
        )
        event.listen(_engine, "connect", _configure_sqlite)
        _SessionFactory = sessionmaker(
            bind=_engine, autoflush=False, expire_on_commit=False, future=True
        )
        logger.info("Engine SQLite criado em %s", database_path)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _SessionFactory is not None
    return _SessionFactory


@contextmanager
def session_scope() -> Iterator[Session]:
    """Sessão com transação: commit no sucesso, rollback na exceção."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception as exc:
        session.rollback()
        # validações são esperadas (mensagem amigável) — log sem traceback
        if isinstance(exc, ValueError):
            logger.error("Transação rejeitada: %s", exc)
        else:
            logger.exception("Erro em transação; rollback executado")
        raise
    finally:
        session.close()


def init_db(path: Path | None = None) -> None:
    """Cria todas as tabelas na primeira inicialização (idempotente).

    - bancos novos recebem o schema completo via ``create_all`` e são
      carimbados com ``SCHEMA_REVISION`` (compatível com o Alembic);
    - mudanças de schema futuras são aplicadas por ``alembic upgrade head``.
    """
    engine = get_engine(path)
    Base.metadata.create_all(engine)
    _stamp_schema_revision(engine)
    logger.info("Banco de dados verificado/criado")


def _stamp_schema_revision(engine: Engine) -> None:
    """Garante que ``alembic_version`` aponte para a revisão atual do schema."""
    with engine.begin() as conn:
        exists = conn.execute(
            text(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='alembic_version'"
            )
        ).scalar()
        if not exists:
            conn.execute(
                text(
                    "CREATE TABLE alembic_version ("
                    "version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
                )
            )
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": SCHEMA_REVISION},
            )
            return
        current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if not current:
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": SCHEMA_REVISION},
            )


def reset_engine() -> None:
    """Descarta o engine atual (uso em testes)."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


def integrity_check() -> str:
    """Executa ``PRAGMA integrity_check`` e retorna o resultado."""
    with get_engine().connect() as conn:
        result = conn.execute(text("PRAGMA integrity_check")).scalar()
    return str(result)


def foreign_key_violations() -> list[dict]:
    """Lista violações de chave estrangeira pendentes (diagnóstico)."""
    with get_engine().connect() as conn:
        rows = conn.execute(text("PRAGMA foreign_key_check")).fetchall()
    return [{"table": r[0], "rowid": r[1], "parent": r[2]} for r in rows]
