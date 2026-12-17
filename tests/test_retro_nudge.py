"""E28-T3: the learn stage runs the retro scan and nudges a human about new patterns (AC-07).

Expectations come from the E28 spec (AC-07) and design note ("Summary", "Test seams"): after
the summary is written the driver runs `retro.py scan`; new patterns are printed as
`retro: <n> new pattern(s): <kinds>; run retro.py scan` and added to the closing handoff's
`## Next`. A scan that fails only adds a warning, and the job still finishes.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

import pipeline
from tests._pipeline import JOB, sidecar
from tests._pipeline_driver import call, read
from tests._pipeline_slices import (
    DEBUG_FIX,
    merge,
    one_task_plan,
    slice_turns,
    start,
    to_slices,
    turns,
)

NUDGE = "retro: 1 new pattern(s): check:python/tests; run retro.py scan"


def _earlier_job(root: Path) -> None:
    """A finished job whose gate also failed python/tests."""
    path = sidecar(root, "e30-earlier", "summary")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'version = 1\njob = "e30-earlier"\n\n[[gates]]\ntask = "E30-T1"\n'
        'commit = "0123abc"\nverdict = "fail"\nfailed = ["python/tests"]\n',
        encoding="utf-8",
    )


def _red_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> Path:
    script = turns(one_task_plan(), slice_turns(red=True), {"debugger": [DEBUG_FIX]})
    root, _, _ = start(tmp_path, monkeypatch, capsys, script)
    assert to_slices(root, monkeypatch, capsys) == 0
    merge(root)
    return root


def _summary(root: Path) -> dict[str, Any]:
    with sidecar(root, JOB, "summary").open("rb") as f:
        return tomllib.load(f)


@pytest.mark.ac("E28-AC-07")
def test_a_new_pattern_is_printed_and_added_to_the_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _red_job(tmp_path, monkeypatch, capsys)
    _earlier_job(root)
    code, out, _ = call(root, monkeypatch, capsys, "run", JOB)
    assert code == 0
    assert NUDGE in out
    handoff = _summary(root)["handoff"]
    assert NUDGE in handoff.split("## Next", 1)[1].split("## Open questions", 1)[0]
    assert read(root)["status"] == "done"


@pytest.mark.ac("E28-AC-07")
def test_no_nudge_without_a_new_pattern(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _red_job(tmp_path, monkeypatch, capsys)
    code, out, _ = call(root, monkeypatch, capsys, "run", JOB)
    assert code == 0
    assert "retro:" not in out
    assert "retro:" not in _summary(root)["handoff"]


@pytest.mark.ac("E28-AC-07")
def test_a_failing_scan_only_adds_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _red_job(tmp_path, monkeypatch, capsys)
    _earlier_job(root)

    def broken() -> Any:
        raise RuntimeError("retro exploded")

    monkeypatch.setattr(pipeline, "_retro", broken)
    code, _, _ = call(root, monkeypatch, capsys, "run", JOB)
    assert code == 0
    record = read(root)
    assert record["status"] == "done"
    assert any("retro exploded" in w for w in record["warnings"])
