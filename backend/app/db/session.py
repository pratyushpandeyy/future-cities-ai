from collections.abc import Generator
import logging
import time

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.db.config import DATABASE_URL

logger = logging.getLogger("future_cities_ai.db")


class Base(DeclarativeBase):
    pass


try:
    _connect_args = (
        {"connect_timeout": 2}
        if DATABASE_URL and DATABASE_URL.startswith("postgresql")
        else {}
    )
    engine = (
        create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)
        if DATABASE_URL
        else None
    )
except ImportError:
    engine = None

SessionLocal = (
    sessionmaker(autocommit=False, autoflush=False, bind=engine)
    if engine
    else None
)

_POSTGIS_HEALTH_COOLDOWN_SECONDS = 30.0
_postgis_last_check_ts: float = 0.0
_postgis_cached_ok: bool | None = None
_postgis_last_error: str | None = None


def is_database_configured() -> bool:
    return engine is not None and SessionLocal is not None


def reset_postgis_health_cache() -> None:
    global _postgis_last_check_ts, _postgis_cached_ok, _postgis_last_error
    _postgis_last_check_ts = 0.0
    _postgis_cached_ok = None
    _postgis_last_error = None


def get_postgis_last_error() -> str | None:
    return _postgis_last_error


def is_postgis_available(force_check: bool = False) -> bool:
    """Return True if PostgreSQL + PostGIS extension + spatial tables are reachable.

    Uses a 30-second cooldown after an unreachable check so requests fall back
    immediately to Python without repeatedly waiting for TCP timeouts.
    """
    global _postgis_last_check_ts, _postgis_cached_ok, _postgis_last_error

    if not is_database_configured() or engine is None:
        _postgis_cached_ok = False
        _postgis_last_error = "DATABASE_URL is not configured"
        return False

    now = time.monotonic()
    if (
        not force_check
        and _postgis_cached_ok is not None
        and (now - _postgis_last_check_ts) < _POSTGIS_HEALTH_COOLDOWN_SECONDS
    ):
        return _postgis_cached_ok

    _postgis_last_check_ts = now
    try:
        with engine.connect() as conn:
            ext_ok = conn.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')")
            ).scalar()
            if not ext_ok:
                _postgis_cached_ok = False
                _postgis_last_error = "PostGIS extension is not installed in target database"
                return False
            tbl_ok = conn.execute(
                text(
                    "SELECT (to_regclass('public.spatial_admin_units') IS NOT NULL) "
                    "AND (to_regclass('public.spatial_h3_cells') IS NOT NULL)"
                )
            ).scalar()
            if not tbl_ok:
                _postgis_cached_ok = False
                _postgis_last_error = "PostGIS spatial tables are not yet initialised"
                return False
        _postgis_cached_ok = True
        _postgis_last_error = None
        return True
    except Exception as exc:
        _postgis_cached_ok = False
        _postgis_last_error = f"{type(exc).__name__}: {exc}"
        logger.debug("PostGIS health check failed (entering 30s fallback cooldown): %s", _postgis_last_error)
        return False


def ensure_postgis_schema() -> None:
    """Idempotently enable PostGIS extension and create all SQLAlchemy tables & GiST indexes."""
    if not is_database_configured() or engine is None:
        raise RuntimeError("DATABASE_URL is not configured.")
    # Import models so Base.metadata includes all spatial tables
    import app.db.models  # noqa: F401

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.create_all(bind=engine)
    reset_postgis_health_cache()


def get_db_session() -> Generator[Session, None, None]:
    if SessionLocal is None:
        raise RuntimeError("DATABASE_URL is not configured")

    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()
