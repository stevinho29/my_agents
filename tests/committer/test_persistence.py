from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore

from committer.persistence import get_checkpointer, get_store


def test_store_is_persisted_in_sqlite(tmp_path):
    path = str(tmp_path / "db.sqlite")
    get_store(path).put(("committer", "reviews"), "k", {"decision": "accepted"})
    item = get_store(path).get(("committer", "reviews"), "k")  # new connection
    assert item.value == {"decision": "accepted"}


def test_checkpointer_creates_the_database_directory(tmp_path):
    path = tmp_path / "nested" / "db.sqlite"
    get_checkpointer(str(path))
    assert path.exists()


def test_unreachable_postgres_falls_back_to_sqlite(monkeypatch, tmp_path):
    monkeypatch.setenv("COMMITTER_DATABASE_URI", "postgres://u:p@127.0.0.1:1/db")
    monkeypatch.setenv("COMMITTER_DB_PATH", str(tmp_path / "db.sqlite"))
    assert isinstance(get_checkpointer(), SqliteSaver)
    assert isinstance(get_store(), SqliteStore)
