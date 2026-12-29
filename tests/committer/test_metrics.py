import subprocess
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from committer import nodes
from committer.agent import agent
from committer.exceptions import RepositoryError
from committer.metrics import UsageCallback, estimate_cost


def test_estimate_cost():
    assert estimate_cost("claude-sonnet-4-6", 1_000_000, 1_000_000) == 18.0
    assert estimate_cost("unknown-model", 10, 10) is None


def test_usage_callback_sums_calls():
    cb = UsageCallback()
    msg = AIMessage(
        content="x",
        usage_metadata={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
    )
    result = LLMResult(generations=[[ChatGeneration(message=msg)]])
    cb.on_llm_end(result)
    cb.on_llm_end(result)
    assert (cb.input_tokens, cb.output_tokens) == (20, 8)


class FakeLLM:
    """Stands in for with_structured_output: reports usage through the callbacks."""

    def invoke(self, messages, config=None):
        msg = AIMessage(
            content="x",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
            },
        )
        for cb in config["callbacks"]:
            cb.on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]))
        return {
            "commits": [{"title": "feat: add a", "files": ["a.txt"]}],
            "tool_calls": [],
        }


@pytest.fixture
def repo(tmp_path, monkeypatch):
    home = tmp_path
    repo = home / "repo"
    repo.mkdir()
    for cmd in (["init"], ["remote", "add", "origin", "https://example.com/x.git"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
    (repo / "a.txt").write_text("hello")
    monkeypatch.setattr("pathlib.Path.home", lambda: home)
    monkeypatch.setattr(nodes, "model_with_structured_output", FakeLLM())
    monkeypatch.setattr(nodes, "model_commits_only", FakeLLM())
    return repo


def test_run_emits_metrics(repo, caplog):
    caplog.set_level("DEBUG", logger="committer")
    graph = agent()
    # agent() configures logging with propagate=False: re-enable it for caplog
    import logging

    logging.getLogger("committer").propagate = True
    graph.invoke(
        {"relative_path": "repo", "dry_run": True},
        {"configurable": {"thread_id": "metrics"}},
    )

    metrics = {
        r.metric: r for r in caplog.records if getattr(r, "event", None) == "metric"
    }
    assert metrics["run_tokens_in"].value == 100
    assert metrics["run_tokens_out"].value == 20
    assert metrics["run_cost_usd"].value == estimate_cost(nodes.MODEL_NAME, 100, 20)
    assert metrics["run_commits"].value == 1
    assert metrics["apply_commits_failed"].value == 0
    nodes_timed = {
        r.node
        for r in caplog.records
        if getattr(r, "metric", None) == "node_latency_ms"
    }
    assert nodes_timed == {
        "path_analyser",
        "exclude_files",
        "generate_list_of_commits",
        "apply_commits",
    }
    assert all(
        r.thread_id is None or isinstance(r.thread_id, str)
        for r in caplog.records
        if hasattr(r, "thread_id")
    )


def test_check_run_alerts(caplog):
    from committer import metrics

    rt = SimpleNamespace(execution_info=SimpleNamespace(thread_id="t", run_id="r"))
    caplog.set_level("INFO", logger="committer")
    import logging

    logging.getLogger("committer").propagate = True

    metrics.check_run_alerts(rt, cost_usd=0.01, elapsed_ms=1000, apply_failed=False)
    assert not [r for r in caplog.records if getattr(r, "event", None) == "alert"]

    metrics.check_run_alerts(rt, cost_usd=99, elapsed_ms=10_000_000, apply_failed=True)
    alerts = {r.alert for r in caplog.records if getattr(r, "event", None) == "alert"}
    assert alerts == {"run_cost_high", "run_latency_high", "apply_commits_failed"}


def test_node_failure_emits_alert(tmp_path, monkeypatch, caplog):
    import logging

    caplog.set_level("INFO", logger="committer")
    graph = agent()
    logging.getLogger("committer").propagate = True
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    with pytest.raises(RepositoryError, match="does not exist"):
        graph.invoke(
            {"relative_path": "missing", "dry_run": True},
            {"configurable": {"thread_id": "alert"}},
        )
    assert any(getattr(r, "alert", None) == "node_failed" for r in caplog.records)


def test_plan_review_feedback_is_logged(repo, caplog):
    import logging

    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    caplog.set_level("DEBUG", logger="committer")
    graph = agent().builder.compile(checkpointer=InMemorySaver())
    logging.getLogger("committer").propagate = True
    cfg = {"configurable": {"thread_id": "t1"}}

    out = graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    assert out["__interrupt__"][0].value["commits"][0]["title"] == "feat: add a"

    edited = {"commits": [{"title": "feat: renamed", "files": ["a.txt"]}]}
    graph.invoke(Command(resume=edited), cfg)
    reviews = [r for r in caplog.records if getattr(r, "metric", None) == "plan_review"]
    assert [r.decision for r in reviews] == ["modified"]
    assert reviews[0].titles_changed == 2


def test_apply_commits_really_commits(repo, monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    for k, v in {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }.items():
        monkeypatch.setenv(k, v)
    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t2"}}
    graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    out = graph.invoke(Command(resume=True), cfg)

    assert out["commits"][0]["status"] == "done"
    log = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert log.strip() == "feat: add a"
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert status == ""


def test_staging_failure_skips_commit(repo, monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    class BadLLM(FakeLLM):
        def invoke(self, messages, config=None):
            r = super().invoke(messages, config)
            r["commits"][0]["files"] = ["a.txt"]
            return r

    monkeypatch.setattr(nodes, "model_with_structured_output", BadLLM())
    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t3"}}
    graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    # the file disappears between the plan and the application: git add fails
    (repo / "a.txt").unlink()
    out = graph.invoke(Command(resume=True), cfg)
    assert out["commits"][0]["status"] == "staging_failed"
    assert out["in_error"] is True


def test_invalid_review_is_asked_again(repo):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t4"}}
    graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)

    out = graph.invoke(Command(resume={"approve": True}), cfg)  # typo: refused
    payload = out["__interrupt__"][0].value
    assert payload["errors"] and payload["commits"]

    out = graph.invoke(Command(resume=False), cfg)  # valid answer: rejected
    assert "__interrupt__" not in out
    assert (repo / "a.txt").exists()


def test_too_many_invalid_reviews_reject_the_plan(repo):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    from committer.const import MAX_REVIEW_ATTEMPTS

    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t5"}}
    out = graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    for _ in range(MAX_REVIEW_ATTEMPTS):
        assert "__interrupt__" in out
        out = graph.invoke(Command(resume="nope"), cfg)
    assert "__interrupt__" not in out
    assert (
        subprocess.run(
            ["git", "log"], cwd=repo, capture_output=True, check=False
        ).returncode
        != 0
    )  # nothing committed
