"""Persistence of checkpoints (resume after an interrupt) and store.

Postgres if COMMITTER_DATABASE_URI points to a reachable server, SQLite otherwise.
The LangGraph API server replaces both with its own persistence: this choice only
applies when the graph runs outside of it.
"""

import logging
import os
import sqlite3
from functools import lru_cache
from pathlib import Path

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from langgraph.store.sqlite import SqliteStore
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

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


# Cached: agent() can be called many times, one connection is enough.
# A failed connection raises, so it is not cached and is retried next time.
@lru_cache
def _connect_postgres(uri: str) -> psycopg.Connection:
    return psycopg.connect(
        uri,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        connect_timeout=3,
    )


def _postgres() -> psycopg.Connection | None:
    """Connection to COMMITTER_DATABASE_URI, None if unset or unreachable."""
    uri = os.environ.get("COMMITTER_DATABASE_URI")
    if not uri:
        return None
    try:
        return _connect_postgres(uri)
    except psycopg.OperationalError as error:
        logger.warning("Postgres unreachable, falling back to SQLite: %s", error)
        return None


def get_checkpointer(path: str | None = None) -> BaseCheckpointSaver:
    """An explicit path always means SQLite."""
    if path is None and (conn := _postgres()):
        saver = PostgresSaver(conn)
        saver.setup()
        return saver
    return SqliteSaver(_connect(path or db_path()))


def get_store(path: str | None = None) -> BaseStore:
    """An explicit path always means SQLite."""
    if path is None and (conn := _postgres()):
        store = PostgresStore(conn)
    else:
        store = SqliteStore(_connect(path or db_path()))
    store.setup()
    return store
