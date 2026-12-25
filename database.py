"""The only way to the database. It can read, it cannot write, and it cannot run for ever."""

import logging
import os
import sqlite3
import time
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

log = logging.getLogger("orders-mcp")  # goes to stderr: stdout belongs to the MCP protocol
TIME_LIMIT = 2.0  # seconds per query


def path() -> Path:
    return Path(os.environ.get("SHOP_DB") or Path(__file__).with_name("shop.db"))


def read(sql: str, params: dict, limit: int) -> tuple[list[dict], bool]:
    """Runs one query. Returns at most `limit` rows, and whether there were more."""
    if not path().exists():
        raise ToolError("The shop database does not exist yet. Ask the user to run: python seed.py")
    started = time.monotonic()
    # mode=ro: SQLite itself refuses every write, whatever the SQL says.
    db = sqlite3.connect(f"{path().resolve().as_uri()}?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.set_progress_handler(lambda: time.monotonic() - started > TIME_LIMIT, 10_000)
        rows = [dict(r) for r in db.execute(f"{sql} LIMIT :_limit", {**params, "_limit": limit + 1})]
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise ToolError(f"The query took longer than {TIME_LIMIT:g} seconds. Try a shorter period.") from e
        raise
    finally:
        db.close()
    log.info("%d rows in %.0f ms %s", len(rows[:limit]), (time.monotonic() - started) * 1000, params)
    return rows[:limit], len(rows) > limit
