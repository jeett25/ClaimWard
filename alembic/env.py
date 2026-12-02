"""Alembic environment.

Two things are deliberate here.

**The URL comes from the application, not from alembic.ini.** `alembic.ini`
ships no `sqlalchemy.url`, because `backend/database/session.py` normalises the
URL in two ways that matter and would otherwise be bypassed: it rewrites a
hosting platform's `postgres://` scheme, and it pins the driver to whichever of
psycopg/psycopg2 is actually installed (SQLAlchemy 2.1 changed the default for
a bare `postgresql://` URL). A URL in the ini file would drift from the one the
app uses, which is the worst kind of migration bug -- migrations applied to a
different database than the one being served.

**`render_as_batch`** is enabled for SQLite, which cannot `ALTER COLUMN`.
Alembic emits a copy-and-move table instead. Migrations normally run only
against Postgres, since the test suite builds its schema straight from the
models, but this costs nothing and keeps a migration runnable on both.
"""
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# Importing the entities module is what populates Base.metadata. Without it
# autogenerate sees an empty model and cheerfully proposes dropping every
# table in the database.
from backend.database.session import Base, db_url
import backend.models.entities  # noqa: F401  (registers all tables)

config = context.config

# Hand the application's normalised URL to Alembic.
config.set_main_option("sqlalchemy.url", db_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

IS_SQLITE = db_url.startswith("sqlite")


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting ('alembic upgrade head --sql')."""
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=IS_SQLITE,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # compare_type catches a column whose type changed in the models
            # but not in the database -- Numeric(10, 2) widened, say, which
            # autogenerate ignores by default and which silently truncates
            # money.
            compare_type=True,
            compare_server_default=True,
            render_as_batch=IS_SQLITE,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
