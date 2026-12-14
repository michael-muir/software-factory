"""E28/T1: the job summary records each gate run's failed checks and each stop for a human.

Covers E28 AC-01 and AC-02. Expectations come from the E28 spec and design note ("Summary"):
each `gates` entry gets `failed`, the run's failed checks as `<profile>/<check>`, and the
record keeps a `stops` table of `{stage, task, reason, at}` that the summary copies.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

from tests._pipeline import JOB, git, sidecar
from tests._pipeline_driver import call, read
from tests._pipeline_slices import (
    BRANCH1,
    DEBUG_FIX,
    drive,
    merge,
    one_task_plan,
    slice_turns,
    start,
    to_slices,
    turns,
)


def summary_of(root: Path) -> dict[str, Any]:
    with sidecar(root, JOB, "summary").open("rb") as f:
        return tomllib.load(f)


@pytest.mark.ac("E28-AC-01")
def test_each_gate_entry_lists_its_failed_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = turns(one_task_plan(), slice_turns(red=True), {"debugger": [DEBUG_FIX]})
    root, _, _ = start(tmp_path, monkeypatch, capsys, script)
    assert to_slices(root, monkeypatch, capsys) == 0
    merge(root)
    assert drive(root, monkeypatch, capsys) == 0
    gates = summary_of(root)["gates"]
    assert [g["verdict"] for g in gates][:2] == ["fail", "pass"]
    assert gates[0]["failed"] == ["python/tests"]
    assert all(g["failed"] == [] for g in gates if g["verdict"] == "pass")


@pytest.mark.ac("E28-AC-02")
def test_each_stop_is_kept_in_the_record_and_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = turns(one_task_plan(), slice_turns(leave_todo=True))
    root, _, _ = start(tmp_path, monkeypatch, capsys, script)
    assert to_slices(root, monkeypatch, capsys) == 1
    record = read(root)
    [stop] = record["stops"]
    assert (stop["stage"], stop["task"]) == ("ship", record["task"])
    assert stop["reason"] == record["reason"] != ""
    assert str(stop["at"])

    git(root, "push", "-q", "origin", f"factory/{JOB}-t1-1:refs/heads/{BRANCH1}")
    assert call(root, monkeypatch, capsys, "adopt", JOB, "--pr", BRANCH1, "--by", "po")[0] == 0
    merge(root)
    assert drive(root, monkeypatch, capsys) == 0
    [kept] = summary_of(root)["stops"]
    assert (kept["stage"], kept["reason"]) == ("ship", stop["reason"])


@pytest.mark.ac("E28-AC-02")
def test_a_job_that_never_stopped_has_an_empty_stops_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _, _ = start(tmp_path, monkeypatch, capsys, turns(one_task_plan(), slice_turns()))
    assert to_slices(root, monkeypatch, capsys) == 0
    assert read(root)["stops"] == []
    merge(root)
    assert drive(root, monkeypatch, capsys) == 0
    assert summary_of(root).get("stops", []) == []
