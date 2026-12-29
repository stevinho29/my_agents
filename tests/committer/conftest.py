from types import SimpleNamespace

import pytest

from committer import nodes
from tests.committer.git_helpers import git


@pytest.fixture(autouse=True)
def sqlite_db(tmp_path_factory, monkeypatch):
    """Each test gets its own SQLite file, never the real one."""
    monkeypatch.setenv(
        "COMMITTER_DB_PATH", str(tmp_path_factory.mktemp("db") / "committer.sqlite")
    )


@pytest.fixture
def runtime():
    """Minimal stand-in for langgraph's Runtime (what format_log reads)."""
    return SimpleNamespace(
        execution_info=SimpleNamespace(thread_id="thread-test", run_id="run-test")
    )


class TwoCommitsLLM:
    def invoke(self, messages, config=None):
        return {
            "commits": [
                {"title": "feat: a", "files": ["a.txt"]},
                {"title": "feat: b", "files": ["b.txt"]},
                {"title": "feat: c", "files": ["c.txt"]},
            ],
            "tool_calls": [],
        }


@pytest.fixture(params=["with_head", "unborn"])
def repo(request, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init")
    git(repo, "remote", "add", "origin", "https://example.com/x.git")
    monkeypatch.setenv("LC_ALL", "C")  # git messages are matched in english
    for k, v in {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }.items():
        monkeypatch.setenv(k, v)
    if request.param == "with_head":
        (repo / "base.txt").write_text("base")
        git(repo, "add", "base.txt")
        git(repo, "commit", "-m", "init")
    for name in "abc":
        (repo / f"{name}.txt").write_text(name)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.setattr(nodes, "model_with_structured_output", TwoCommitsLLM())
    monkeypatch.setattr(nodes, "model_commits_only", TwoCommitsLLM())
    return repo
