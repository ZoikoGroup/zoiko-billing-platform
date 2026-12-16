"""Which database migration the app is on, and which one the code expects.

Reported by /ready so a deploy smoke test can prove the database is at the revision the new code needs (the 4 Dec 2026
incident: new code running against an un-migrated database). Revision ids only; no connection details.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from sqlalchemy import text

logger = logging.getLogger("zoiko_billing")
_BACKEND = Path(__file__).resolve().parent.parent.parent


_code_head: Optional[str] = None


def code_head() -> Optional[str]:
    """The single Alembic head in the migration files shipped with this code (None if not exactly one).

    Reading it imports every migration file, so it is done once per process (main.py's lifespan warms it up) and not
    on each /ready call. A failure is not remembered. The database side is never cached: it must always be current."""
    global _code_head
    if _code_head is None:
        _code_head = _read_code_head()
    return _code_head


def _read_code_head() -> Optional[str]:
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        config = Config(str(_BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(_BACKEND / "alembic"))
        heads = ScriptDirectory.from_config(config).get_heads()
        return heads[0] if len(heads) == 1 else None
    except Exception:  # never let a diagnostics helper break readiness
        logger.warning("could not read the alembic head from the migration files", exc_info=True)
        return None


def database_revision(engine) -> Optional[str]:
    """The revision recorded in the database (None when the table is missing or unreadable)."""
    try:
        with engine.connect() as conn:
            rows = [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version"))]
        return rows[0] if len(rows) == 1 else None
    except Exception:
        return None


def schema_status(engine) -> dict:
    current, head = database_revision(engine), code_head()
    return {"current": current, "head": head, "up_to_date": bool(current and head and current == head)}
