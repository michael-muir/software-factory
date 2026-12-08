"""#103: `pipeline.py run` returns only once the daemon has ended the runner job it closed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import pipeline
from tests._pipeline import JOB
from tests._pipeline_driver import (
    PLAN,
    FakeRunner,
    call,
    driver_repo,
    new_job,
    read,
    script,
    use_runner,
)


class LaggingRunner(FakeRunner):
    """A daemon that ends a closed job only after `lag` more status reads, or never."""

    def __init__(self, root: Path, lag: int | None) -> None:
        super().__init__(root)
        self.lag = lag
        self.reads_after_close: dict[str, int] = {}

    def close(self, job_id: str) -> None:
        self.calls.append(("close", job_id))
        self.jobs[job_id]["closed"] = True
        self.reads_after_close[job_id] = 0

    def status(self, job_id: str) -> dict[str, Any]:
        if job_id in self.reads_after_close:
            self.reads_after_close[job_id] += 1
            if self.lag is not None and self.reads_after_close[job_id] > self.lag:
                self.jobs[job_id]["status"] = "succeeded"
        return super().status(job_id)


def _start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    lag: int | None,
) -> tuple[Path, LaggingRunner]:
    root = driver_repo(tmp_path, monkeypatch)
    script(tmp_path, monkeypatch, PLAN)
    fake = LaggingRunner(root, lag)
    use_runner(monkeypatch, fake)
    new_job(root, monkeypatch, capsys, tmp_path)
    return root, fake


def test_run_returns_after_the_daemon_ends_the_closed_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, fake = _start(tmp_path, monkeypatch, capsys, lag=3)
    assert call(root, monkeypatch, capsys, "run", JOB)[0] == 0
    assert fake.jobs[f"{JOB}-p1"]["status"] == "succeeded"
    assert read(root)["warnings"] == []


def test_a_job_the_daemon_never_ends_is_a_warning_not_a_hang(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(pipeline, "CLOSE_WAIT_S", 0.2)
    root, fake = _start(tmp_path, monkeypatch, capsys, lag=None)
    assert call(root, monkeypatch, capsys, "run", JOB)[0] == 0
    assert fake.jobs[f"{JOB}-p1"]["status"] == "running"
    warnings = read(root)["warnings"]
    assert any(f"{JOB}-p1 had not ended" in w for w in warnings), warnings
