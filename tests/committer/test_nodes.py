import subprocess

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END
from langgraph.types import Command

from committer import nodes
from committer.agent import agent
from committer.state import ToolCall, ToolResult
from tests.committer.git_helpers import git


class ScriptedLLM:
    """Fake structured-output model: returns the scripted answers in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def invoke(self, messages, config=None):
        self.calls.append(messages)
        return self.answers.pop(0)


PLAN = {
    "commits": [
        {"title": "feat: a", "files": ["a.txt"]},
        {"title": "feat: b", "files": ["b.txt"]},
        {"title": "feat: c", "files": ["c.txt"]},
    ],
    "tool_calls": [],
}


def generation_state(repo, **overrides):
    state = {
        "relative_path": "repo",
        "absolute_path": str(repo),
        "tool_results": [],
        "tool_rounds": 0,
        "file_paths": ["a.txt", "b.txt", "c.txt"],
    }
    return {**state, **overrides}


# --- path_analyser ---------------------------------------------------------


def test_path_analyser_ok(repo, runtime):
    result = nodes.path_analyser({"relative_path": "repo"}, runtime=runtime)
    assert result["absolute_path"] == str(repo)
    # per-run counters are reset at the start of a run
    assert (result["input_tokens"], result["output_tokens"], result["in_error"]) == (
        0,
        0,
        False,
    )


def test_path_analyser_rejects_absolute_path(repo, runtime):
    with pytest.raises(Exception, match="relative path"):
        nodes.path_analyser({"relative_path": str(repo)}, runtime=runtime)


def test_path_analyser_rejects_unknown_directory(repo, runtime):
    with pytest.raises(Exception, match="does not exist"):
        nodes.path_analyser({"relative_path": "nope"}, runtime=runtime)


def test_path_analyser_rejects_non_git_directory(repo, tmp_path, runtime):
    (tmp_path / "plain").mkdir()
    with pytest.raises(Exception, match="not a git repo"):
        nodes.path_analyser({"relative_path": "plain"}, runtime=runtime)


def test_path_analyser_rejects_repo_without_remote(repo, runtime):
    git(repo, "remote", "remove", "origin")
    with pytest.raises(Exception, match="no remote"):
        nodes.path_analyser({"relative_path": "repo"}, runtime=runtime)


def test_path_analyser_rejects_locked_repo(repo, runtime):
    (repo / ".git" / "index.lock").write_text("")
    with pytest.raises(Exception, match="locked"):
        nodes.path_analyser({"relative_path": "repo"}, runtime=runtime)


# --- is_there_any_unstaged_file / exclude_files ----------------------------


def test_unstaged_files_are_detected(repo, runtime):
    assert (
        nodes.is_there_any_unstaged_file({"absolute_path": str(repo)}, runtime)
        == "exclude_files"
    )


def test_clean_repo_ends_the_run(repo, runtime):
    git(repo, "add", ".")
    git(repo, "commit", "-m", "everything")
    assert (
        nodes.is_there_any_unstaged_file({"absolute_path": str(repo)}, runtime) == END
    )


def test_exclude_files(repo, runtime):
    # excluded by the exclusion list or by .gitignore: never sent to the LLM
    (repo / ".env").write_text("DEBUG_API_KEY=TOTO")
    (repo / ".vscode").mkdir()
    (repo / ".vscode" / "settings.json").write_text("{}")
    (repo / ".gitignore").write_text("ignored.log\n")
    (repo / "ignored.log").write_text("noise")

    result = nodes.exclude_files({"absolute_path": str(repo)}, runtime=runtime)
    assert result["file_paths"] == [".gitignore", "a.txt", "b.txt", "c.txt"]


# --- execute_tools ---------------------------------------------------------


def tools_state(repo, path, name="cat"):
    return {
        "absolute_path": str(repo),
        "tool_calls": [ToolCall(name=name, path=path)],
        "tool_results": [],
        "tool_rounds": 0,
    }


def test_execute_tools_ok(repo, runtime):
    result = nodes.execute_tools(tools_state(repo, "a.txt"), runtime=runtime)
    assert result["tool_calls"] == []
    assert result["tool_results"] == [ToolResult(tool="cat", path="a.txt", output="a")]
    assert result["tool_rounds"] == 1


@pytest.mark.parametrize(
    "path",
    [
        ".env",  # excluded
        "unknown.txt",  # does not exist
        "../../unknown.txt",  # outside of the repository
        "..",  # directory outside of the repository
    ],
)
def test_execute_tools_returns_an_error_instead_of_raising(repo, runtime, path):
    (repo / ".env").write_text("SECRET=1")
    result = nodes.execute_tools(tools_state(repo, path), runtime=runtime)
    assert result["tool_results"][0]["output"].startswith("error:")
    assert "SECRET" not in result["tool_results"][0]["output"]


def test_execute_tools_rejects_directory(repo, runtime):
    (repo / "sub").mkdir()
    result = nodes.execute_tools(tools_state(repo, "sub"), runtime=runtime)
    assert result["tool_results"][0]["output"].startswith("error:")


def test_execute_tools_unknown_tool(repo, runtime):
    result = nodes.execute_tools(tools_state(repo, "a.txt", name="rm"), runtime=runtime)
    assert result["tool_results"][0]["output"] == "error: unknown tool rm"


# --- generate_list_of_commits ---------------------------------------------


def test_generate_list_of_commits(repo, runtime, monkeypatch):
    llm = ScriptedLLM(PLAN)
    monkeypatch.setattr(nodes, "model_with_structured_output", llm)

    result = nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)

    assert result["tool_calls"] == []
    assert result["commits"] == [
        {
            "title": f"feat: {n}",
            "status": "pending",
            "files": [{"path": f"{n}.txt", "content": n}],
        }
        for n in "abc"
    ]
    # the LLM got the repository tree and the content of the files
    prompt = llm.calls[0][1].content
    assert "## Repository tree" in prompt and '"content": "a"' in prompt


def test_generate_requests_tools_for_unknown_files(repo, runtime, monkeypatch):
    (repo / "other.txt").write_text("other")
    llm = ScriptedLLM(
        {"commits": [], "tool_calls": [{"name": "cat", "path": "other.txt"}]}
    )
    monkeypatch.setattr(nodes, "model_with_structured_output", llm)

    result = nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)

    assert result["tool_calls"] == [{"name": "cat", "path": "other.txt"}]
    assert "commits" not in result  # the LLM will answer again after the tool round


def test_generate_ignores_requests_for_known_files(repo, runtime, monkeypatch):
    # a.txt is already provided: no tool round, the LLM is forced to answer
    first = ScriptedLLM(
        {"commits": [], "tool_calls": [{"name": "cat", "path": "a.txt"}]}
    )
    final = ScriptedLLM(PLAN)
    monkeypatch.setattr(nodes, "model_with_structured_output", first)
    monkeypatch.setattr(nodes, "model_commits_only", final)

    result = nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)

    assert result["tool_calls"] == []
    assert len(result["commits"]) == 3
    assert len(final.calls) == 1


def test_generate_uses_commits_only_model_when_budget_is_exhausted(
    repo, runtime, monkeypatch
):
    with_tools = ScriptedLLM()  # must not be called
    final = ScriptedLLM(PLAN)
    monkeypatch.setattr(nodes, "model_with_structured_output", with_tools)
    monkeypatch.setattr(nodes, "model_commits_only", final)

    state = generation_state(repo, tool_rounds=nodes.MAX_TOOL_ROUNDS)
    result = nodes.generate_list_of_commits(state, runtime=runtime)

    assert len(result["commits"]) == 3
    assert "budget is exhausted" in final.calls[0][1].content


def test_generate_fails_without_commits(repo, runtime, monkeypatch):
    monkeypatch.setattr(
        nodes,
        "model_with_structured_output",
        ScriptedLLM({"commits": [], "tool_calls": []}),
    )
    with pytest.raises(Exception, match="No commit"):
        nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)


def test_generate_fails_when_a_file_is_not_covered(repo, runtime, monkeypatch):
    plan = {
        "commits": [{"title": "feat: a", "files": ["a.txt", "b.txt"]}],
        "tool_calls": [],
    }
    monkeypatch.setattr(nodes, "model_with_structured_output", ScriptedLLM(plan))
    with pytest.raises(Exception, match="c.txt has not been included"):
        nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)


def test_generate_ignores_invented_paths(repo, runtime, monkeypatch):
    plan = {
        "commits": [
            {"title": "feat: a", "files": ["a.txt", "ghost.txt"]},
            {"title": "feat: bc", "files": ["b.txt", "c.txt"]},
        ],
        "tool_calls": [],
    }
    monkeypatch.setattr(nodes, "model_with_structured_output", ScriptedLLM(plan))
    result = nodes.generate_list_of_commits(generation_state(repo), runtime=runtime)
    assert [f["path"] for f in result["commits"][0]["files"]] == ["a.txt"]


def test_generate_truncates_uv_lock(repo, runtime, monkeypatch):
    (repo / "uv.lock").write_text("x" * 10_000)
    llm = ScriptedLLM(
        {
            "commits": [
                {
                    "title": "chore: lock",
                    "files": ["a.txt", "b.txt", "c.txt", "uv.lock"],
                }
            ],
            "tool_calls": [],
        }
    )
    monkeypatch.setattr(nodes, "model_with_structured_output", llm)
    state = generation_state(repo, file_paths=["a.txt", "b.txt", "c.txt", "uv.lock"])
    nodes.generate_list_of_commits(state, runtime=runtime)
    prompt = llm.calls[0][1].content
    assert nodes.TRUNCATED_INPUT in prompt and "x" * 100 not in prompt


# --- routing ---------------------------------------------------------------


def test_route_after_generation():
    assert (
        nodes.route_after_generation({"tool_calls": [{"name": "cat", "path": "a"}]})
        == "execute_tools"
    )
    assert nodes.route_after_generation({"tool_calls": []}) == "apply_commits"


def test_route_after_apply():
    assert nodes.route_after_apply({"in_error": True}) == "rollback"
    assert nodes.route_after_apply({"in_error": False}) == END


# --- apply_commits ---------------------------------------------------------


def commit_titles(repo):
    r = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.stdout.splitlines() if r.returncode == 0 else []


def test_apply_commits_dry_run_returns_nothing(repo, runtime):
    commits = [
        {
            "title": "feat: a",
            "status": "pending",
            "files": [{"path": "a.txt", "content": "a"}],
        }
    ]
    before = commit_titles(repo)
    result = nodes.apply_commits(
        {"absolute_path": str(repo), "commits": commits, "dry_run": True},
        runtime=runtime,
    )
    assert result == {
        "elapsed_ms": result["elapsed_ms"]
    }  # only the latency counter, no commit applied
    assert commits[0]["status"] == "pending"
    assert commit_titles(repo) == before


def start_plan(repo, thread):
    graph = agent().builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": thread}}
    out = graph.invoke({"relative_path": "repo", "dry_run": False}, cfg)
    return graph, cfg, out


def test_apply_commits_rejected_changes_nothing(repo):
    before = commit_titles(repo)
    graph, cfg, out = start_plan(repo, "rejected")
    assert out["__interrupt__"][0].value["commits"][0]["title"] == "feat: a"

    out = graph.invoke(Command(resume=False), cfg)

    assert [c["status"] for c in out["commits"]] == ["pending"] * 3
    assert commit_titles(repo) == before


def test_apply_commits_accepted_creates_the_commits(repo):
    before = commit_titles(repo)
    graph, cfg, _ = start_plan(repo, "accepted")

    out = graph.invoke(Command(resume=True), cfg)

    assert [c["status"] for c in out["commits"]] == ["done"] * 3
    assert out["in_error"] is False
    # the repo is ahead by 3 commits, in the order of the plan
    assert commit_titles(repo) == ["feat: c", "feat: b", "feat: a", *before]
    assert git(repo, "status", "--porcelain") == ""


def test_apply_commits_edited_plan_is_applied(repo):
    before = commit_titles(repo)
    graph, cfg, _ = start_plan(repo, "edited")

    edited = {
        "commits": [
            {"title": "feat: a and b", "files": ["a.txt", "b.txt"]},
            {"title": "feat: c", "files": ["c.txt"]},
        ]
    }
    out = graph.invoke(Command(resume=edited), cfg)

    assert [c["status"] for c in out["commits"]] == ["done", "done"]
    assert commit_titles(repo) == ["feat: c", "feat: a and b", *before]
