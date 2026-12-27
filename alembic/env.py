"""Configuração do Alembic para o Music Collection Manager.

- ``target_metadata`` aponta para os modelos do aplicativo;
- a URL do banco é resolvida por ``app.core.paths`` (multiplataforma),
  podendo ser sobrescrita pela variável de ambiente ``MCM_DATABASE_URL``
  (usada nos testes);
- ``render_as_batch=True`` porque o SQLite não suporta ALTER complexo.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

# Permite importar o pacote ``app`` executando alembic de qualquer diretório
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic import context  # noqa: E402
from sqlalchemy import pool  # noqa: E402

from app.core import paths  # noqa: E402
from app.database.models import Base  # noqa: E402

config = context.config

# Quando executado de dentro do aplicativo, não mexe na configuração de
# logging (os handlers do app devem ser preservados).
if config.config_file_name is not None and os.environ.get(
    "MCM_SKIP_ALEMBIC_LOGCONFIG"
) != "1":
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    override = os.environ.get("MCM_DATABASE_URL")
    if override:
        return override
    return f"sqlite:///{paths.db_path()}"


def run_migrations_offline() -> None:
    """Roda migrações em modo offline (gera SQL sem conexão)."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Roda migrações conectando ao banco do aplicativo."""
    from sqlalchemy import engine_from_config

    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _database_url()
    engine = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
