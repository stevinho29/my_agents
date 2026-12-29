"""SQLite persistence: checkpoints (resume after an interrupt) and store."""

import os
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore

DEFAULT_DB_PATH = ".committer/committer.sqlite"


def db_path() -> str:
    """COMMITTER_DB_PATH, or ":memory:" for a throwaway database (tests)."""
    return os.environ.get("COMMITTER_DB_PATH", DEFAULT_DB_PATH)


def _connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: LangGraph runs sync nodes in a thread pool.
    # isolation_level=None: autocommit, the savers manage their own transactions.
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")  # readers do not block the writer
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def get_checkpointer(path: str | None = None) -> SqliteSaver:
    return SqliteSaver(_connect(path or db_path()))


def get_store(path: str | None = None) -> SqliteStore:
    store = SqliteStore(_connect(path or db_path()))
    store.setup()
    return store
