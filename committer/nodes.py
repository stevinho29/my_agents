import json
import os
import subprocess
from pathlib import Path
from typing import TypedDict

from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage, SystemMessage
from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from committer.const import (
    EXCLUSION_LIST,
    MAX_REVIEW_ATTEMPTS,
    MAX_TOOL_ROUNDS,
    NO_UNSTAGED_FILE,
)
from committer.exceptions import (
    GitCommandError,
    PlanError,
    RepositoryError,
    RollbackError,
)
from committer.feedback import parse_review, review_plan
from committer.log_config import format_log
from committer.metrics import (
    UsageCallback,
    check_run_alerts,
    emit_alert,
    emit_metric,
    estimate_cost,
    timed_node,
)
from committer.prompts import COMMIT_GENERATOR_SYSTEM_PROMPT
from committer.state import (
    Commit,
    CommitterState,
    FileToCommit,
    LLMCommit,
    ToolCall,
    ToolResult,
)


@timed_node
def path_analyser(state: CommitterState, runtime: Runtime):
    relative_path = state.get("relative_path")

    if relative_path.startswith("/"):
        format_log(
            runtime,
            "only relative path from user's ~ dir are allowed",
            "warning",
            relative_path=relative_path,
        )
        raise RepositoryError("only relative path from user's ~ dir are allowed")

    input_path = Path.home() / relative_path

    if not input_path.exists():
        format_log(
            runtime,
            f"This directory does not exist: {input_path}",
            "warning",
            path=str(input_path),
        )
        raise RepositoryError(f"This directory does not exist: {input_path}")

    git_checks(path=input_path, runtime=runtime)
    format_log(runtime, "Repository checks passed", path=str(input_path))
    # first node of a run: reset the per-run token counters (state is kept per thread)
    return {
        "absolute_path": str(input_path),
        "input_tokens": 0,
        "output_tokens": 0,
        "elapsed_ms": 0,
        "in_error": False,
    }


def git_checks(path: Path, runtime: Runtime):
    if not Path(path / ".git").is_dir():
        format_log(runtime, f"This directory is not a git repo: {path}", "warning")
        raise RepositoryError(f"This directory is not a git repo: {path}")

    result = subprocess.run(
        ["git", "remote", "-v"], text=True, capture_output=True, cwd=path, check=False
    )

    if result.stdout == "":
        format_log(
            runtime,
            "Repository has no remote",
            "error",
            path=str(path),
            stderr=result.stderr,
        )
        raise RepositoryError(f"This repo has no remote server configured: {path}")

    # detect unmerged files / conflicts
    result = subprocess.run(
        ["git", "ls-files", "-u"], text=True, capture_output=True, cwd=path, check=False
    )

    if result.stdout != "":
        format_log(
            runtime,
            "Repository has unmerged files",
            "error",
            path=str(path),
            unmerged=result.stdout,
        )
        raise RepositoryError(
            f"This repo has ongoing conflicts, please fix them before proceeding: {path}"
        )

    # detect if git repo is locked
    result = subprocess.run(
        ["git", "rev-parse", "--git-path", "index.lock"],
        text=True,
        capture_output=True,
        cwd=path,
        check=False,
    )
    # rev-parse always prints the path: the repo is locked only if the file exists
    if (path / result.stdout.strip()).exists():
        format_log(
            runtime,
            "Repository is locked",
            "error",
            path=str(path),
            stderr=result.stderr,
        )
        raise RepositoryError(f"This git repo is locked: {path}")


def is_there_any_unstaged_file(state: CommitterState, runtime: Runtime):
    absolute_path = state.get("absolute_path")
    result = subprocess.run(
        ["git", "status"],
        cwd=absolute_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if NO_UNSTAGED_FILE in result.stdout:
        format_log(runtime, "No file to commit")
        return END
    return "exclude_files"


_EXCLUDED = {e.rstrip("/") for e in EXCLUSION_LIST}


def _is_excluded(file_path: str) -> bool:
    return bool(set(Path(file_path).parts) & _EXCLUDED)


def _must_truncate_file(file_path: Path) -> bool:
    return bool(set(file_path.parts) & {"uv.lock"})


TRUNCATED_INPUT = "truncated to limit tokens consumption"


def _get_unstaged_files(path: Path) -> list[str]:
    # porcelain -z: stable format, "XY path\0" (renames add an extra "old\0" entry)
    result = subprocess.run(
        ["git", "status", "--porcelain", "-z", "-uall"],
        cwd=path,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GitCommandError(result.stderr)

    entries = result.stdout.split("\0")
    files = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry:
            continue
        xy, file_path = entry[:2], entry[3:]
        if xy[0] in "RC":
            i += 1  # skip the original path of a rename/copy
        if "D" in xy:
            continue  # deleted files can't be read
        files.append(file_path)
    return sorted(set(files))


@timed_node
def exclude_files(state: CommitterState, runtime: Runtime) -> dict:
    absolute_path = Path(state.get("absolute_path"))

    try:
        files = _get_unstaged_files(path=absolute_path)
    except Exception as e:
        format_log(runtime, "git status failed", "error", stderr=str(e))
        raise
    total = len(files)
    # --exclude-standard already honors .gitignore; also drop the custom exclusions
    files = [f for f in files if not _is_excluded(f)]
    format_log(
        runtime,
        "Files to commit selected",
        files_count=len(files),
        excluded_count=total - len(files),
    )
    return {"file_paths": files}


def get_repository_tree(path: Path) -> str:
    """All repository file paths (tracked + untracked, .gitignore honored), one per line."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=path,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GitCommandError(result.stderr)

    paths = sorted(set(result.stdout.splitlines()))
    return "\n".join(p for p in paths if not _is_excluded(p))


class CommitsOutput(TypedDict):
    commits: list[LLMCommit]


class ModelOutput(TypedDict):
    commits: list[LLMCommit]
    tool_calls: list[ToolCall]


MODEL_NAME = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
model = init_chat_model(MODEL_NAME, temperature=0)

# the LLM may ask for tool calls (round trips) ...
model_with_structured_output = model.with_structured_output(ModelOutput)
# ... until the budget is exhausted: then it must answer with commits only
model_commits_only = model.with_structured_output(CommitsOutput)


def _read_file(file_path: Path) -> str:
    """Read a file as UTF-8 text; binary files give an empty content."""
    try:
        return file_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return ""


@timed_node
def generate_list_of_commits(state: CommitterState, runtime: Runtime):
    absolute_path = state.get("absolute_path")
    # LangSmith: attach the repository to the LLM runs (the graph-level config
    # only carries static metadata: model, prompt version)
    usage = UsageCallback()
    llm_config = {
        "metadata": {"repo": state.get("relative_path")},
        "tags": ["commit-generation"],
        "callbacks": [usage],
    }
    run_tokens = lambda: {
        "input_tokens": (state.get("input_tokens") or 0) + usage.input_tokens,
        "output_tokens": (state.get("output_tokens") or 0) + usage.output_tokens,
    }

    files = state.get("file_paths")
    tool_results = state.get("tool_results") or []
    can_use_tools = (state.get("tool_rounds") or 0) < MAX_TOOL_ROUNDS

    file_to_commits = []
    for f in files:
        file_path = Path(absolute_path) / f
        content = (
            TRUNCATED_INPUT if _must_truncate_file(file_path) else _read_file(file_path)
        )
        file_to_commits.append(FileToCommit(path=f, content=content))

    contents = {f["path"]: f["content"] for f in file_to_commits}

    human_content = (
        "## Repository tree\n"
        f"{get_repository_tree(Path(absolute_path))}\n\n"
        "## Files to commit\n"
        f"{json.dumps(file_to_commits)}"
    )
    if tool_results:
        human_content += f"\n\n## Tool results\n{json.dumps(tool_results)}"
    if not can_use_tools:
        human_content += (
            "\n\n## Note\nThe tool budget is exhausted: "
            "return the final list of commits now."
        )

    messages = [
        SystemMessage(content=COMMIT_GENERATOR_SYSTEM_PROMPT),
        HumanMessage(content=human_content),
    ]
    llm = model_with_structured_output if can_use_tools else model_commits_only
    format_log(
        runtime,
        "Calling LLM",
        "debug",
        model=MODEL_NAME,
        files_count=len(files),
        tool_round=state.get("tool_rounds") or 0,
        can_use_tools=can_use_tools,
    )
    result = llm.invoke(messages, config=llm_config)

    call_input, call_output = usage.input_tokens, usage.output_tokens
    emit_metric(runtime, "llm_tokens_in", call_input, "tokens", model=MODEL_NAME)
    emit_metric(runtime, "llm_tokens_out", call_output, "tokens", model=MODEL_NAME)

    tool_calls = result.get("tool_calls") or []
    if can_use_tools and tool_calls:
        # ignore requests for files the LLM already has (provided or already fetched)
        already_known = {r["path"] for r in tool_results} | set(files)
        new_calls = [c for c in tool_calls if c.get("path") not in already_known]
        format_log(runtime, "LLM requested tools", requested=tool_calls, new=new_calls)
        if new_calls:
            # tools first: commits (if any) are ignored, the LLM will answer again
            return {"tool_calls": new_calls, **run_tokens()}
        # nothing new to fetch: force a final answer instead of looping
        result = model_commits_only.invoke(messages, config=llm_config)

    # llm must generate a list of commits
    if not result.get("commits"):
        format_log(runtime, "LLM returned no commit", "error")
        raise PlanError("No commit has been generated")

    # every file must be part of a commit
    paths_taken_in_account = [
        p for c in result.get("commits") or [] for p in c.get("files") or []
    ]
    for file in files:
        if file not in paths_taken_in_account:
            format_log(runtime, "File missing from the LLM plan", "error", file=file)
            raise PlanError(f"{file} has not been included in any commit by the LLM")

    format_log(
        runtime,
        "Commit plan generated",
        commits_count=len(result.get("commits")),
        files_count=len(files),
        titles=[c.get("title") for c in result.get("commits")],
    )
    return {
        **run_tokens(),
        "tool_calls": [],
        "commits": [
            Commit(
                title=c.get("title"),
                status="pending",
                files=[
                    FileToCommit(path=p, content=contents[p])
                    for p in c.get("files")
                    if p in contents  # ignore paths invented by the LLM
                ],
            )
            for c in result.get("commits")
        ],
    }


def _tool_cat(root: Path, path: str) -> str:
    if _is_excluded(path):
        return f"error: access to {path} is not allowed"
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()):
        return f"error: {path} is outside the repository"
    try:
        return _read_file(target)
    except OSError as e:  # missing file, directory, permissions...
        return f"error: {e.strerror}: {path}"


TOOLS = {"cat": _tool_cat}


@timed_node
def execute_tools(state: CommitterState, runtime: Runtime):
    root = Path(state.get("absolute_path"))
    results = []
    for call in state.get("tool_calls") or []:
        tool = TOOLS.get(call.get("name"))
        path = call.get("path", "")
        output = tool(root, path) if tool else f"error: unknown tool {call.get('name')}"
        results.append(ToolResult(tool=call.get("name"), path=path, output=output))
        format_log(
            runtime,
            "Tool executed",
            "warning" if output.startswith("error:") else "info",
            tool=call.get("name"),
            path=path,
            output_size=len(output),
        )
    return {
        "tool_calls": [],
        "tool_results": results,
        "tool_rounds": (state.get("tool_rounds") or 0) + 1,
    }


def route_after_generation(state: CommitterState):
    return "execute_tools" if state.get("tool_calls") else "apply_commits"


def _emit_run_summary(
    runtime: Runtime, state: CommitterState, outcome: str, apply_failed: bool = False
):
    """Run-level metrics, emitted when the graph reaches its last node."""
    input_tokens = state.get("input_tokens") or 0
    output_tokens = state.get("output_tokens") or 0
    emit_metric(runtime, "run_tool_rounds", state.get("tool_rounds") or 0, "count")
    emit_metric(runtime, "run_files", len(state.get("file_paths") or []), "count")
    emit_metric(runtime, "run_commits", len(state.get("commits") or []), "count")
    emit_metric(runtime, "run_tokens_in", input_tokens, "tokens", model=MODEL_NAME)
    emit_metric(runtime, "run_tokens_out", output_tokens, "tokens", model=MODEL_NAME)
    cost = estimate_cost(MODEL_NAME, input_tokens, output_tokens)
    if cost is not None:
        emit_metric(runtime, "run_cost_usd", cost, "usd", model=MODEL_NAME)
    # 1 when apply_commits failed: the failure rate is the mean of this metric
    emit_metric(
        runtime, "apply_commits_failed", int(apply_failed), "bool", outcome=outcome
    )
    check_run_alerts(
        runtime,
        cost_usd=cost,
        elapsed_ms=state.get("elapsed_ms") or 0,
        apply_failed=apply_failed,
    )


@timed_node
def apply_commits(state: CommitterState, runtime: Runtime):
    absolute_path = state.get("absolute_path")
    commits = state.get("commits")
    dry_run = state.get("dry_run")

    error = False

    if dry_run:
        format_log(runtime, "Dry run activated, no commits will be applied")
        _emit_run_summary(runtime, state, "dry_run")
        return {}

    format_log(runtime, "Waiting for user approval", commits_count=len(commits))
    review = None
    errors: list[dict] = []
    for attempt in range(MAX_REVIEW_ATTEMPTS):
        payload = {
            "message": "You must approve this plan before it is applied",
            "commits": commits,
            # resume with true / false, or {"commits": [{"title", "files": [paths]}]} to edit the plan
        }
        if errors:
            payload["errors"] = errors  # why the previous answer was refused
        try:
            review = parse_review(interrupt(payload))
            break
        except ValidationError as e:
            errors = [{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()]
            format_log(
                runtime,
                "Invalid plan review",
                "warning",
                attempt=attempt + 1,
                errors=errors,
            )
    if review is None:
        # too many invalid answers: nothing is applied
        format_log(
            runtime, "Plan review refused after too many invalid answers", "error"
        )
        review = parse_review(False)

    decision, commits, details = review_plan(review, commits)
    # user feedback: is the proposed plan accepted, modified or rejected?
    emit_metric(runtime, "plan_review", 1, "count", decision=decision, **details)

    if decision == "rejected":
        format_log(runtime, "User has not given his approbation for the generated plan")
        _emit_run_summary(runtime, state, "rejected")
        return {}

    head = _git(absolute_path, "rev-parse", "--verify", "HEAD")
    head_before = (
        head.stdout.strip() if head.returncode == 0 else None
    )  # None: no commit yet

    for commit in commits:
        if error:
            commit["status"] = "canceled"
            continue

        paths = [f["path"] for f in commit.get("files")]
        r = subprocess.run(
            ["git", "add", "--", *paths],
            cwd=absolute_path,
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            format_log(
                runtime,
                "git add failed",
                "error",
                title=commit.get("title"),
                stderr=r.stderr,
            )
            commit["status"] = "staging_failed"
            error = True
            continue  # nothing staged: do not try to commit
        r = subprocess.run(
            ["git", "commit", "--no-verify", "-m", commit.get("title"), "--", *paths],
            cwd=absolute_path,
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            format_log(
                runtime,
                "git commit failed",
                "error",
                title=commit.get("title"),
                stderr=r.stderr,
            )
            commit["status"] = "commit_failed"
            error = True
        if commit["status"] == "pending":
            commit["status"] = "done"
        format_log(
            runtime,
            "Commit processed",
            title=commit.get("title"),
            status=commit["status"],
        )

    format_log(
        runtime,
        "Commits applied",
        "error" if error else "info",
        commits_count=len(commits),
        in_error=error,
        statuses=[c.get("status") for c in commits],
    )
    _emit_run_summary(
        runtime, state, "failed" if error else "applied", apply_failed=error
    )
    return {"commits": commits, "in_error": error, "head_before": head_before}


def _git(absolute_path: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=absolute_path, capture_output=True, text=True, check=False
    )


def route_after_apply(state: CommitterState):
    return "rollback" if state.get("in_error") else END


@timed_node
def rollback(state: CommitterState, runtime: Runtime):
    """Undo what apply_commits did in this run: all or nothing.

    HEAD goes back to where it was before the first commit (changes stay in the
    working tree) and only the files of the plan are unstaged, so anything the
    user had staged by himself is left alone.
    """
    absolute_path = state.get("absolute_path")
    commits = state.get("commits") or []
    head_before = state.get("head_before")
    paths = [f["path"] for c in commits for f in c.get("files")]

    steps = (
        [["reset", "--soft", head_before]]
        if head_before
        else [["update-ref", "-d", "HEAD"]]
    )
    if paths:
        steps.append(["reset", "-q", "--", *paths])
    for step in steps:
        r = _git(absolute_path, *step)
        if r.returncode != 0:
            format_log(runtime, "Rollback failed", "error", step=step, stderr=r.stderr)
            emit_alert(
                runtime,
                "rollback_failed",
                f"Rollback failed, repository left in a partial state: {absolute_path}",
                stderr=r.stderr,
                head_before=head_before,
            )
            raise RollbackError(f"Rollback failed ({' '.join(step)}): {r.stderr}")

    rolled_back = 0
    for commit in commits:
        if commit["status"] == "done":
            commit["status"] = "rollbacked"
            rolled_back += 1
    format_log(
        runtime,
        "Rollback done",
        commits_rolled_back=rolled_back,
        head_before=head_before,
        statuses=[c.get("status") for c in commits],
    )
    emit_metric(runtime, "rollback_commits", rolled_back, "count")
    return {"commits": commits}
