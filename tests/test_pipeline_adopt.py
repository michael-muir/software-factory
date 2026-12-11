"""#133: `pipeline.py adopt` records a PR opened outside the ship stage and waits for its merge."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests._pipeline import JOB, git
from tests._pipeline_driver import call, read
from tests._pipeline_slices import (
    BRANCH1,
    drive,
    merge,
    one_task_plan,
    remote_head,
    slice_turns,
    start,
    task_entry,
    to_slices,
    turns,
)


def _stopped_at_ship(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Path:
    script = turns(one_task_plan(), slice_turns(leave_todo=True))
    root, _, _ = start(tmp_path, monkeypatch, capsys, script)
    assert to_slices(root, monkeypatch, capsys) == 1
    assert (read(root)["status"], read(root)["stage"]) == ("needs-human", "ship")
    return root


def _push_by_hand(root: Path) -> str:
    git(root, "push", "-q", "origin", f"factory/{JOB}-t1-1:refs/heads/{BRANCH1}")
    return remote_head(root, BRANCH1)


def test_adopt_records_the_pr_and_waits_for_its_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _stopped_at_ship(tmp_path, monkeypatch, capsys)
    pushed = _push_by_hand(root)
    code, out, _ = call(root, monkeypatch, capsys, "adopt", JOB, "--pr", BRANCH1, "--by", "po")
    assert code == 0, out
    record = read(root)
    assert record["status"] == "awaiting-merge"
    entry = task_entry(root)
    assert (entry["pr"], entry["branch"], entry["head"]) == (BRANCH1, BRANCH1, pushed)
    assert entry["merged"] is False
    assert record["decisions"][-1]["verdict"] == "adopt"
    assert all(r.get("closed") for r in record["runs"] if r.get("task") == entry["id"])
    assert drive(root, monkeypatch, capsys) == 0
    assert read(root)["status"] == "awaiting-merge"
    merge(root)
    drive(root, monkeypatch, capsys)
    assert task_entry(root)["merged"] is True


def test_adopt_needs_the_branch_on_origin_or_a_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _stopped_at_ship(tmp_path, monkeypatch, capsys)
    code, _, err = call(root, monkeypatch, capsys, "adopt", JOB, "--pr", "9", "--by", "po")
    assert code == 2 and "--head" in err
    assert read(root)["status"] == "needs-human"


def test_adopt_refuses_a_job_that_is_not_at_ship(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = turns(one_task_plan(), slice_turns())
    root, _, _ = start(tmp_path, monkeypatch, capsys, script)
    assert drive(root, monkeypatch, capsys) == 0
    code, _, err = call(root, monkeypatch, capsys, "adopt", JOB, "--pr", "9", "--by", "po")
    assert code == 1 and "not ship" in err


def test_adopt_refuses_a_job_already_awaiting_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _, _ = start(tmp_path, monkeypatch, capsys, turns(one_task_plan(), slice_turns()))
    assert to_slices(root, monkeypatch, capsys) == 0
    code, _, err = call(root, monkeypatch, capsys, "adopt", JOB, "--pr", "9", "--by", "po")
    assert code == 1 and "awaiting-merge" in err
