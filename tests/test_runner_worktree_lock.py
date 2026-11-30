"""E16/T5: the runner's git worktree changes hold a cross-process lock, and a half-made add retries.

Covers E16 AC-09 (amended 30 Nov 2026, issue #123) and AC-12. On the product owner's Windows
machine two daemons ran `git worktree add` in one repo at once, and one failed with
`fatal: failed to read .git/worktrees/<id>/commondir: No such file or directory`. Expectations
come from the amended spec and the task's seams: `run.worktree_lock(store, timeout=None)`,
`run.LockTimeout`, `run.add_worktree(repo, worktree, branch, base)`, `WORKTREE_LOCK_TIMEOUT`
(read at call time) and `WORKTREE_ADD_RETRY_PAUSE`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

import run as runner
from tests._daemon import (
    Clock,
    branch_exists,
    claims,
    make_daemon,
    record,
    tick_until,
    until,
)
from tests._runner import RUN_PY, factory_dir, git, job_dir, real, runner_repo, submit

PY = [sys.executable, "-c", "pass"]
RUNNER_DIR = str(RUN_PY.parent)
HALF_MADE = {
    "commondir": "fatal: failed to read .git/worktrees/j1/commondir: No such file or directory\n",
    "gitdir": "fatal: failed to read .git/worktrees/j1/gitdir: No such file or directory\n",
}

# argv: runner dir, store, go file, out file. Waits for the go file, then holds the lock 0.3 s.
HOLD_BRIEFLY = (
    "import json, os, sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
    "import run\n"
    "while not os.path.exists(sys.argv[3]): time.sleep(0.01)\n"
    "with run.worktree_lock(Path(sys.argv[2])):\n"
    "    s = time.time(); time.sleep(0.3); e = time.time()\n"
    "Path(sys.argv[4]).write_text(json.dumps([s, e]), encoding='utf-8')\n"
)

# argv: runner dir, store, ready file. Holds the lock until it is killed.
HOLD_FOREVER = (
    "import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import run\n"
    "with run.worktree_lock(Path(sys.argv[2])):\n"
    "    Path(sys.argv[3]).write_text('held', encoding='utf-8'); time.sleep(120)\n"
)

# argv: runner dir, repo, go file, out file, process number, adds. Adds worktrees as fast as it can.
ADD_MANY = (
    "import json, os, sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
    "import run\n"
    "repo = run.find_repo(Path(sys.argv[2])); n = sys.argv[5]; results = []\n"
    "while not os.path.exists(sys.argv[3]): time.sleep(0.01)\n"
    "for i in range(int(sys.argv[6])):\n"
    "    path = repo.main.parent / 'many' / f'w{n}-{i}'\n"
    "    done = run.add_worktree(repo, path, f'many/w{n}-{i}', 'main')\n"
    "    results.append([str(path), done.returncode, done.stderr])\n"
    "Path(sys.argv[4]).write_text(json.dumps(results), encoding='utf-8')\n"
)


def spawn(*args: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return runner_repo(tmp_path)


@pytest.fixture
def children() -> Iterator[list[subprocess.Popen[bytes]]]:
    started: list[subprocess.Popen[bytes]] = []
    yield started
    for child in started:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=30)


@pytest.fixture
def held(
    repo: Path, tmp_path: Path, children: list[subprocess.Popen[bytes]]
) -> subprocess.Popen[bytes]:
    """Another process holding the worktree lock of `repo`."""
    ready = tmp_path / "ready"
    child = spawn("-c", HOLD_FOREVER, RUNNER_DIR, str(factory_dir(repo)), str(ready))
    children.append(child)
    assert until(ready.exists, timeout=60), "the holder never took the lock"
    return child


def worktrees(repo: Path) -> set[str]:
    listing = git(repo, "worktree", "list", "--porcelain")
    return {
        real(ln[len("worktree ") :]) for ln in listing.splitlines() if ln.startswith("worktree")
    }


def fake_half_made(
    monkeypatch: pytest.MonkeyPatch, message: str, failures: int
) -> list[tuple[str, ...]]:
    """Make the first `failures` adds fail as a half-made entry would, leaving a partial folder
    and branch behind; return the args of every `git worktree add` the runner makes."""
    real_git = runner._git
    adds: list[tuple[str, ...]] = []

    def fake(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("worktree", "add"):
            adds.append(args)
            if len(adds) <= failures:
                branch, path, base = args[args.index("-b") + 1], Path(args[-2]), args[-1]
                assert real_git(cwd, "branch", branch, base).returncode == 0
                path.mkdir(parents=True, exist_ok=True)
                (path / "partial.txt").write_text("left by a failed add\n", encoding="utf-8")
                return subprocess.CompletedProcess(["git", *args], 128, "", message)
        return real_git(cwd, *args)

    monkeypatch.setattr(runner, "_git", fake)
    monkeypatch.setattr(runner, "WORKTREE_ADD_RETRY_PAUSE", 0.0)
    return adds


# --- the lock -----------------------------------------------------------------------------------


@pytest.mark.ac("E16-AC-09")
def test_processes_holding_the_worktree_lock_never_overlap(
    repo: Path, tmp_path: Path, children: list[subprocess.Popen[bytes]]
) -> None:
    store, go = factory_dir(repo), tmp_path / "go"
    outs = [tmp_path / f"span{n}.json" for n in range(3)]
    for out in outs:
        children.append(spawn("-c", HOLD_BRIEFLY, RUNNER_DIR, str(store), str(go), str(out)))
    time.sleep(1.0)  # let the interpreters start, so they contend for the lock
    go.write_text("go", encoding="utf-8")
    for child in children:
        assert child.wait(timeout=120) == 0
    spans = sorted(json.loads(out.read_text(encoding="utf-8")) for out in outs)
    assert len(spans) == 3
    for (_, end), (start, _) in pairwise(spans):
        assert start >= end, f"two holders overlapped: {spans}"
    assert (store / "worktree.lock").is_file()


@pytest.mark.ac("E16-AC-09")
def test_the_lock_is_released_after_use_and_after_an_error(repo: Path) -> None:
    store = factory_dir(repo)
    with runner.worktree_lock(store, timeout=5):
        pass
    with pytest.raises(ValueError), runner.worktree_lock(store, timeout=5):
        raise ValueError("boom")
    started = time.monotonic()
    with runner.worktree_lock(store, timeout=5):
        pass
    assert time.monotonic() - started < 4


@pytest.mark.ac("E16-AC-09")
def test_a_lock_not_got_in_time_raises_a_clear_error(
    repo: Path, held: subprocess.Popen[bytes]
) -> None:
    store = factory_dir(repo)
    started = time.monotonic()
    with pytest.raises(runner.LockTimeout) as raised, runner.worktree_lock(store, timeout=0.5):
        pytest.fail("got a lock another process holds")
    waited = time.monotonic() - started
    assert 0.4 <= waited < 10
    message = str(raised.value)
    assert "worktree.lock" in message
    assert "0.5" in message


@pytest.mark.ac("E16-AC-09")
def test_a_job_fails_with_the_lock_named_when_the_lock_times_out(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    held: subprocess.Popen[bytes],
) -> None:
    monkeypatch.setattr(runner, "WORKTREE_LOCK_TIMEOUT", 0.5)
    job = submit(repo, monkeypatch, capsys, "--", *PY)
    daemon, clock = make_daemon(repo), Clock()
    assert tick_until(daemon, clock, lambda: (job_dir(repo, job) / "job.toml").is_file())
    data = record(repo, job)
    assert data["status"] == "failed"
    assert "worktree.lock" in data["reason"]
    assert not Path(data["worktree"]).exists()
    assert not branch_exists(repo, f"factory/{job}")
    assert claims(repo) == []


# --- retrying a half-made add -------------------------------------------------------------------


@pytest.mark.ac("E16-AC-09")
@pytest.mark.parametrize("missing", sorted(HALF_MADE))
def test_an_add_that_meets_a_half_made_entry_is_cleaned_up_and_retried_once(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    adds = fake_half_made(monkeypatch, HALF_MADE[missing], failures=1)
    path = tmp_path / "wt" / "one"
    done = runner.add_worktree(runner.find_repo(repo), path, "factory/one", "main")
    assert done.returncode == 0, done.stderr
    assert len(adds) == 2
    assert (path / "README.md").is_file()
    assert not (path / "partial.txt").exists(), "the partial folder was not cleaned up"
    assert branch_exists(repo, "factory/one")
    assert real(path) in worktrees(repo)


@pytest.mark.ac("E16-AC-09")
def test_a_job_succeeds_after_one_half_made_add(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    adds = fake_half_made(monkeypatch, HALF_MADE["commondir"], failures=1)
    job = submit(repo, monkeypatch, capsys, "--", *PY)
    daemon, clock = make_daemon(repo), Clock()
    assert tick_until(
        daemon,
        clock,
        lambda: (
            (job_dir(repo, job) / "job.toml").is_file()
            and record(repo, job)["status"] in ("succeeded", "failed")
        ),
    )
    assert record(repo, job)["status"] == "succeeded", record(repo, job)["reason"]
    assert len(adds) == 2


@pytest.mark.ac("E16-AC-09")
def test_a_second_half_made_add_fails_the_job_and_leaves_nothing_behind(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    adds = fake_half_made(monkeypatch, HALF_MADE["commondir"], failures=2)
    job = submit(repo, monkeypatch, capsys, "--", *PY)
    daemon, clock = make_daemon(repo), Clock()
    assert tick_until(daemon, clock, lambda: (job_dir(repo, job) / "job.toml").is_file())
    data = record(repo, job)
    assert data["status"] == "failed"
    assert "commondir" in data["reason"]
    assert len(adds) == 2, "retried more than once"
    assert not Path(data["worktree"]).exists()
    assert not branch_exists(repo, f"factory/{job}")
    assert claims(repo) == []


@pytest.mark.ac("E16-AC-09")
def test_other_add_failures_are_not_retried(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    adds = fake_half_made(monkeypatch, HALF_MADE["commondir"], failures=0)
    job = submit(repo, monkeypatch, capsys, "--base", "no-such-ref", "--", *PY)
    daemon, clock = make_daemon(repo), Clock()
    assert tick_until(daemon, clock, lambda: (job_dir(repo, job) / "job.toml").is_file())
    assert record(repo, job)["status"] == "failed"
    assert len(adds) == 1


# --- many processes at once ---------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.ac("E16-AC-09")
@pytest.mark.ac("E16-AC-12")
def test_many_concurrent_adds_from_several_processes_all_succeed(
    repo: Path, tmp_path: Path, children: list[subprocess.Popen[bytes]]
) -> None:
    go, processes, each = tmp_path / "go", 4, 5
    outs = [tmp_path / f"adds{n}.json" for n in range(processes)]
    for n, out in enumerate(outs):
        children.append(
            spawn("-c", ADD_MANY, RUNNER_DIR, str(repo), str(go), str(out), str(n), str(each))
        )
    time.sleep(1.0)  # let the interpreters start, so their adds race
    go.write_text("go", encoding="utf-8")
    for child in children:
        assert child.wait(timeout=300) == 0
    results: list[Any] = [r for out in outs for r in json.loads(out.read_text(encoding="utf-8"))]
    assert len(results) == processes * each
    failed = [(path, err) for path, code, err in results if code != 0]
    assert failed == [], f"concurrent adds failed: {failed}"
    listed = worktrees(repo)
    for path, _, _ in results:
        assert real(path) in listed
        assert (Path(path) / "README.md").is_file()
