"""Database engine and session factory.

The URL is normalised before use, for two reasons that both bite silently:

1. **Driver selection.** SQLAlchemy 2.1 changed the default driver for a bare
   `postgresql://` URL from psycopg2 to psycopg (v3). A project pinning
   psycopg2-binary therefore fails at import with "No module named 'psycopg'"
   even though a perfectly good driver is installed. We pin the URL to whichever
   driver is actually importable.

2. **`postgres://` scheme.** Managed platforms (Heroku, Railway, Render and
   friends) hand out connection strings beginning `postgres://`, which
   SQLAlchemy refuses outright. One rename makes those work.
"""
from importlib.util import find_spec

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.core.config import settings


def _available_postgres_driver() -> str | None:
    """The installed PostgreSQL driver, newest first."""
    for module, driver in (("psycopg", "psycopg"), ("psycopg2", "psycopg2")):
        if find_spec(module) is not None:
            return driver
    return None


def normalise_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]

    if url.startswith("postgresql://"):
        driver = _available_postgres_driver()
        if driver:
            url = f"postgresql+{driver}://" + url[len("postgresql://"):]

    return url


db_url = normalise_database_url(settings.DATABASE_URL)
is_sqlite = db_url.startswith("sqlite")

connect_args = {"check_same_thread": False} if is_sqlite else {}

engine = create_engine(
    db_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    echo=False,
)

# SQLite ignores foreign keys unless asked not to.
#
# This branch is reached only by tests/conftest.py, which points DATABASE_URL
# at its own throwaway SQLite file. There is no SQLite path in production --
# the settings object refuses to start without an explicit DATABASE_URL. The
# branch stays because SQLite is why the suite runs in ~22s with no database
# server, and foreign keys must be enforced there or the tests would be
# checking weaker constraints than production actually has.
if is_sqlite:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
