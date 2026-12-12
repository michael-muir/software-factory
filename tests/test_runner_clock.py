"""#107: `run.py clock` restarts an open job's time-cap clock, and the pipeline restarts it at
each new stage of a runner job, so a slice's later stages get the whole cap."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests._daemon import T0, FakeStart, make_daemon, record
from tests._halt import factory_repo
from tests._runner import call, job_dir, submit

PY = [sys.executable, "-c", "pass"]
HALF_MINUTE = "[runner]\njob_timeout_minutes = 0.5\n"


def _started(repo: Path, job: str) -> dt.datetime:
    value = record(repo, job)["started"]
    assert isinstance(value, dt.datetime)
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def _restart_at(repo: Path, job: str, when: dt.datetime) -> None:
    (job_dir(repo, job) / "clock").write_text(when.isoformat() + "\n", encoding="utf-8")


def test_a_restarted_clock_gives_the_job_the_whole_cap_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = factory_repo(tmp_path, HALF_MINUTE)
    job = submit(repo, monkeypatch, capsys, "--open")
    daemon = make_daemon(repo, FakeStart())
    daemon.tick(T0)
    began = _started(repo, job)
    _restart_at(repo, job, began + dt.timedelta(seconds=20))
    daemon.tick(began + dt.timedelta(seconds=49))
    assert record(repo, job)["status"] == "running"
    daemon.tick(began + dt.timedelta(seconds=50))
    data = record(repo, job)
    assert (data["status"], data["reason"]) == ("halted", "time cap (0.5 min)")


def test_a_clock_file_from_before_the_start_or_unreadable_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = factory_repo(tmp_path, HALF_MINUTE)
    job = submit(repo, monkeypatch, capsys, "--open")
    daemon = make_daemon(repo, FakeStart())
    daemon.tick(T0)
    began = _started(repo, job)
    _restart_at(repo, job, began - dt.timedelta(hours=1))
    daemon.tick(began + dt.timedelta(seconds=30))
    assert record(repo, job)["status"] == "halted"

    other = submit(repo, monkeypatch, capsys, "--open")
    daemon.tick(began + dt.timedelta(seconds=31))
    (job_dir(repo, other) / "clock").write_text("not a time\n", encoding="utf-8")
    second = _started(repo, other)
    daemon.tick(second + dt.timedelta(seconds=30))
    assert record(repo, other)["status"] == "halted"


def test_clock_writes_the_restart_for_an_open_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = factory_repo(tmp_path, HALF_MINUTE)
    job = submit(repo, monkeypatch, capsys, "--open")
    before = dt.datetime.now(dt.UTC)
    assert call(repo, monkeypatch, capsys, "clock", job)[0] == 0
    text = (job_dir(repo, job) / "clock").read_text(encoding="utf-8").strip()
    assert dt.datetime.fromisoformat(text) >= before - dt.timedelta(seconds=1)


@pytest.mark.parametrize(
    ("args", "code"),
    [(("--", *PY), 1), (("--open",), 0)],
)
def test_clock_refuses_a_job_that_is_not_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: tuple[str, ...],
    code: int,
) -> None:
    repo = factory_repo(tmp_path, HALF_MINUTE)
    job = submit(repo, monkeypatch, capsys, *args)
    assert call(repo, monkeypatch, capsys, "clock", job)[0] == code


def test_clock_refuses_an_unknown_job_and_a_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = factory_repo(tmp_path, HALF_MINUTE)
    assert call(repo, monkeypatch, capsys, "clock", "no-such-job")[0] == 2
    job = submit(repo, monkeypatch, capsys, "--open")
    assert call(repo, monkeypatch, capsys, "clock", job, "--", *PY)[0] == 2


# --- the pipeline restarts the clock at each new stage of a runner job --------------------------


def test_the_pipeline_restarts_the_clock_at_each_new_stage_only() -> None:
    import pipeline

    class Clocked:
        def __init__(self) -> None:
            self.clocked: list[str] = []

        def clock(self, job_id: str) -> None:
            self.clocked.append(job_id)

    driver: Any = object.__new__(pipeline.Driver)
    driver.runner = Clocked()
    driver.job = SimpleNamespace(record={"warnings": []})
    run = {"id": "j-t1-1", "stages": ["test"]}
    driver._restart_clock(run)
    assert driver.runner.clocked == ["j-t1-1"]


def test_a_runner_without_clock_or_that_refuses_it_only_warns() -> None:
    import pipeline

    class Refusing:
        def clock(self, job_id: str) -> None:
            raise pipeline.RunnerError("job j is halted")

    driver: Any = object.__new__(pipeline.Driver)
    driver.job = SimpleNamespace(record={"warnings": []})
    driver.runner = object()
    driver._restart_clock({"id": "j", "stages": ["test"]})
    assert driver.rec["warnings"] == []
    driver.runner = Refusing()
    driver._restart_clock({"id": "j", "stages": ["test"]})
    assert driver.rec["warnings"] == ["time cap not restarted for j: job j is halted"]
