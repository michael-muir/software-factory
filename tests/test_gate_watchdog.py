"""#143: a SIGKILLed gate leaves no check running on POSIX."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import gate

posix = pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL and sessions are POSIX")

GRANDCHILD = """
import sys, time
from pathlib import Path
beat = Path(sys.argv[1])
while True:
    with beat.open("a") as f:
        f.write(".")
    time.sleep(0.05)
"""

CHILD = """
import subprocess, sys
subprocess.run([sys.executable, sys.argv[1], sys.argv[2]])
"""

GATE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import gate
here = Path(sys.argv[2])
argv = [sys.executable, str(here / "child.py"), str(here / "grandchild.py"), str(here / "beat")]
gate._execute(argv, here, 600)
"""


def _wait_for(path: Path) -> None:
    deadline = time.monotonic() + 30
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert path.exists(), f"{path.name} never appeared"


def _still_beating(beat: Path) -> bool:
    time.sleep(1.0)
    size = beat.stat().st_size
    time.sleep(1.0)
    return beat.stat().st_size != size


@posix
def test_a_sigkilled_gate_leaves_no_check_running(tmp_path: Path) -> None:
    (tmp_path / "grandchild.py").write_text(GRANDCHILD, encoding="utf-8")
    (tmp_path / "child.py").write_text(CHILD, encoding="utf-8")
    beat = tmp_path / "beat"
    here = str(Path(gate.__file__).parent)
    runner = subprocess.Popen(
        [sys.executable, "-c", GATE, here, str(tmp_path)], start_new_session=True
    )
    try:
        _wait_for(beat)
        if sys.platform != "win32":  # as E16's runner kills a job
            os.killpg(runner.pid, signal.SIGKILL)
        runner.wait(timeout=10)
        deadline = time.monotonic() + 10
        while _still_beating(beat) and time.monotonic() < deadline:
            pass
        assert not _still_beating(beat), "the check outlived the gate"
    finally:
        if runner.poll() is None:
            runner.kill()


@posix
def test_a_finished_check_stands_the_watchdog_down(tmp_path: Path) -> None:
    code, output, timed_out = gate._execute([sys.executable, "-c", "print('hi')"], tmp_path, 60)
    assert (code, timed_out) == (0, False)
    assert b"hi" in output


def test_there_is_no_watchdog_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert gate._watch(12345) is None
    gate._release(None)
