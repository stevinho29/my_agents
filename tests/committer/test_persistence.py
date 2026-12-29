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
