import subprocess

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from committer.agent import agent
from tests.committer.git_helpers import git


def run(repo, thread, before_resume=lambda: None):
    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": thread}}
    graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    before_resume()
    return graph.invoke(Command(resume=True), cfg)


def test_failure_rolls_back_every_commit(repo):
    head_before = (
        git(repo, "rev-parse", "HEAD") if (repo / "base.txt").exists() else None
    )
    # b.txt disappears before the plan is applied: the 2nd commit fails
    out = run(repo, "t1", lambda: (repo / "b.txt").unlink())

    assert [c["status"] for c in out["commits"]] == [
        "rollbacked",
        "staging_failed",
        "canceled",
    ]
    assert out["in_error"] is True
    # no commit of the run is left, files are back in the working tree, nothing staged
    log = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert "feat: a" not in log
    if head_before is not None:
        assert log.strip() == "init"
        assert git(repo, "rev-parse", "HEAD") == head_before
    assert (repo / "a.txt").read_text() == "a"
    assert git(repo, "diff", "--cached", "--name-only").strip() == ""
    assert "a.txt" in git(repo, "status", "--porcelain")


def test_success_does_not_roll_back(repo):
    out = run(repo, "t2")
    assert [c["status"] for c in out["commits"]] == ["done", "done", "done"]
    assert out["in_error"] is False
    assert git(repo, "log", "--format=%s").splitlines()[:3] == [
        "feat: c",
        "feat: b",
        "feat: a",
    ]


def test_rollback_keeps_files_staged_by_the_user(repo):
    # excluded from the plan (EXCLUSION_LIST) but staged by the user
    (repo / ".vscode").mkdir()
    (repo / ".vscode" / "settings.json").write_text("{}")
    git(repo, "add", "-f", ".vscode/settings.json")
    out = run(repo, "t3", lambda: (repo / "b.txt").unlink())

    assert out["in_error"] is True
    assert (
        git(repo, "diff", "--cached", "--name-only").strip() == ".vscode/settings.json"
    )


def test_interrupted_plan_survives_a_restart(repo):
    """The plan waiting for approval is read back from SQLite by a new graph."""
    first = agent()
    cfg = {"configurable": {"thread_id": "restart"}}
    out = first.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    assert "__interrupt__" in out

    second = agent()  # new connections on the same file: like a server restart
    out = second.invoke(Command(resume=True), cfg)
    assert [c["status"] for c in out["commits"]] == ["done"] * 3
