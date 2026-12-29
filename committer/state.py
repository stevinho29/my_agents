from typing import Literal, TypedDict


class FileToCommit(TypedDict):
    path: str
    content: str


class Commit(TypedDict):
    title: str
    files: list[FileToCommit]
    status: Literal[
        "done", "staging_failed", "commit_failed", "pending", "canceled", "rollbacked"
    ]


class LLMCommit(TypedDict):
    """Commit as returned by the LLM: paths only, contents are rebuilt in code."""

    title: str
    files: list[str]


class ToolCall(TypedDict):
    name: Literal["cat"]
    path: str


class ToolResult(TypedDict):
    tool: str
    path: str
    output: str


class CommitterState(TypedDict):
    commits: list[Commit]
    file_paths: list[str]
    relative_path: str
    absolute_path: str
    tool_calls: list[ToolCall]
    tool_results: list[ToolResult]
    tool_rounds: int
    input_tokens: int
    output_tokens: int
    head_before: str | None  # HEAD before apply_commits, target of the rollback
    elapsed_ms: float  # cumulated node latency of the run (human wait excluded)
    dry_run: bool = True
    in_error: bool = False
