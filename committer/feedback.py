"""User review of the commit plan: accepted, modified or rejected.

The `interrupt()` of apply_commits is resumed with one of (validated by PlanReview):
  - False / None / {"approved": False}      -> rejected
  - True / {"approved": True}               -> accepted as proposed
  - {"commits": [{"title", "files": [paths]}]} -> the user's version of the plan:
    "modified" if it differs from the proposal, "accepted" otherwise
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from committer.state import Commit, FileToCommit

Decision = Literal["accepted", "modified", "rejected"]


class PlanCommit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1)
    files: list[str] = Field(min_length=1)

    @field_validator("files", mode="before")
    @classmethod
    def _paths_or_file_objects(cls, files: Any) -> Any:
        # accept the shape of the proposal ({"path", "content"}) as well as plain paths
        if isinstance(files, list):
            return [
                f["path"] if isinstance(f, dict) and "path" in f else f for f in files
            ]
        return files


class PlanReview(BaseModel):
    """What the user sends back when the plan interrupt is resumed."""

    model_config = ConfigDict(extra="forbid")

    approved: bool = True
    commits: list[PlanCommit] | None = Field(default=None, min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _shortcuts(cls, data: Any) -> Any:
        # True / False / None are shortcuts for {"approved": ...}
        if data is None or isinstance(data, bool):
            return {"approved": bool(data)}
        if isinstance(data, dict) and not data:
            raise ValueError("empty answer: send true, false or a plan")
        return data


def _signature(commits: list[dict]) -> list[tuple[str, tuple[str, ...]]]:
    sig = []
    for c in commits:
        files = [f["path"] if isinstance(f, dict) else f for f in c.get("files") or []]
        sig.append((c.get("title", ""), tuple(sorted(files))))
    return sorted(sig)


def parse_review(resume: Any) -> PlanReview:
    """Validate the user's answer; raises pydantic.ValidationError when invalid."""
    return PlanReview.model_validate(resume)


def review_plan(
    review: PlanReview, proposed: list[Commit]
) -> tuple[Decision, list[Commit], dict]:
    """Return (decision, commits to apply, details for the feedback metric)."""
    if review.approved and review.commits is not None:
        edited = review.commits
        contents = {f["path"]: f["content"] for c in proposed for f in c["files"]}
        commits = [
            Commit(
                title=c.title,
                status="pending",
                files=[
                    FileToCommit(path=p, content=contents[p])
                    for p in c.files
                    if p in contents  # ignore paths unknown to the proposal
                ],
            )
            for c in edited
        ]
        commits = [c for c in commits if c["files"]]
        before, after = _signature(proposed), _signature(commits)
        details = {
            "commits_before": len(proposed),
            "commits_after": len(commits),
            "titles_changed": len({t for t, _ in before} ^ {t for t, _ in after}),
        }
        return ("accepted" if before == after else "modified"), commits, details

    if review.approved:
        return "accepted", proposed, {}
    return "rejected", proposed, {}
