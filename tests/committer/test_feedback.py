import pytest
from pydantic import ValidationError

from committer.feedback import parse_review
from committer.feedback import review_plan as _review_plan


def review_plan(resume, proposed):
    return _review_plan(parse_review(resume), proposed)


def plan():
    return [
        {
            "title": "feat: a",
            "status": "pending",
            "files": [{"path": "a.py", "content": "A"}],
        },
        {
            "title": "fix: b",
            "status": "pending",
            "files": [{"path": "b.py", "content": "B"}],
        },
    ]


def test_accept_and_reject():
    assert review_plan(True, plan())[0] == "accepted"
    assert review_plan({"approved": True}, plan())[0] == "accepted"
    assert review_plan(False, plan())[0] == "rejected"
    assert review_plan(None, plan())[0] == "rejected"
    assert review_plan({"approved": False}, plan())[0] == "rejected"


def test_unchanged_edit_is_accepted():
    edited = {
        "commits": [
            {"title": "fix: b", "files": ["b.py"]},
            {"title": "feat: a", "files": ["a.py"]},
        ]
    }
    decision, commits, _ = review_plan(edited, plan())
    assert decision == "accepted"
    assert commits[1]["files"][0]["content"] == "A"


def test_modified_title_and_unknown_path():
    edited = {
        "commits": [
            {"title": "feat: better a", "files": ["a.py", "ghost.py"]},
            {"title": "fix: b", "files": ["b.py"]},
        ]
    }
    decision, commits, details = review_plan(edited, plan())
    assert decision == "modified"
    assert [f["path"] for f in commits[0]["files"]] == ["a.py"]
    assert details == {"commits_before": 2, "commits_after": 2, "titles_changed": 2}
    assert all(c["status"] == "pending" for c in commits)


def test_merged_commits_are_modified():
    edited = {"commits": [{"title": "feat: all", "files": ["a.py", "b.py"]}]}
    decision, _commits, details = review_plan(edited, plan())
    assert decision == "modified"
    assert details["commits_after"] == 1


@pytest.mark.parametrize(
    "bad",
    [
        {},  # empty answer
        "yes",  # not a bool
        {"approve": True},  # typo in the key
        {"commits": []},  # empty plan
        {"commits": [{"title": "  ", "files": ["a.py"]}]},  # blank title
        {"commits": [{"title": "feat: a", "files": []}]},  # commit without file
        {"commits": [{"title": "feat: a", "files": ["a.py"], "extra": 1}]},
    ],
)
def test_invalid_answers_are_refused(bad):
    with pytest.raises(ValidationError):
        parse_review(bad)


def test_file_objects_are_accepted_as_paths():
    review = parse_review(
        {"commits": [{"title": "feat: a", "files": [{"path": "a.py", "content": "A"}]}]}
    )
    assert review.commits[0].files == ["a.py"]
