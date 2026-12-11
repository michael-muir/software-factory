"""#111: mutation can run only the tests that name the mutated module, and a stopped gate leaves
no check running."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

import gate
import mutate_python


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_referencing_picks_direct_and_helper_importers_only(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        {
            "src/widget.py": "X = 1\n",
            "tests/_helper.py": "import widget\n",
            "tests/_lister.py": '"""Lists files."""\nFILES = ["src/widget.txt"]\n# widget\n',
            "tests/test_direct.py": "from src import widget\n",
            "tests/test_via_helper.py": "from tests._helper import widget\n",
            "tests/test_runs_it.py": 'SCRIPT = "src/widget.py"\n',
            "tests/test_prose.py": '"""A widget, in prose only."""\nimport tests._lister\n',
            "tests/test_other.py": "import os\n",
        },
    )
    assert mutate_python.referencing_tests(root, ["src/widget.py"]) == [
        "tests/test_direct.py",
        "tests/test_runs_it.py",
        "tests/test_via_helper.py",
    ]


def test_nothing_named_means_the_whole_suite(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"src/lonely.py": "X = 1\n", "tests/test_a.py": "import os\n"})
    assert mutate_python.referencing_tests(root, ["src/lonely.py"]) is None


@pytest.mark.parametrize(
    ("value", "ok"), [('"all"', True), ('"referencing"', True), ('"some"', False), ("1", False)]
)
def test_test_selection_setting_is_checked(tmp_path: Path, value: str, ok: bool) -> None:
    (tmp_path / "pyproject.toml").write_text(
        f"[tool.software-factory.mutation]\ntest-selection = {value}\n", encoding="utf-8"
    )
    if ok:
        assert mutate_python.load_settings(tmp_path).test_selection == value.strip('"')
    else:
        with pytest.raises(mutate_python.HelperError, match="test-selection"):
            mutate_python.load_settings(tmp_path)


def test_the_default_selection_is_all(tmp_path: Path) -> None:
    assert mutate_python.load_settings(tmp_path).test_selection == "all"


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


def test_an_interrupted_check_leaves_no_process_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    beat = tmp_path / "beat"
    (tmp_path / "grandchild.py").write_text(GRANDCHILD, encoding="utf-8")
    (tmp_path / "child.py").write_text(CHILD, encoding="utf-8")

    class Interrupted(subprocess.Popen[bytes]):
        fired = False  # interrupt the check only, not the kill command that follows

        def communicate(self, *args: object, **kwargs: object) -> tuple[bytes, bytes]:
            if Interrupted.fired:
                return super().communicate(*args, **kwargs)  # type: ignore[arg-type]
            Interrupted.fired = True
            deadline = time.monotonic() + 30
            while not beat.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            raise KeyboardInterrupt

    monkeypatch.setattr(subprocess, "Popen", Interrupted)
    argv = [sys.executable, str(tmp_path / "child.py"), str(tmp_path / "grandchild.py"), str(beat)]
    with pytest.raises(KeyboardInterrupt):
        gate._execute(argv, tmp_path, 600)
    monkeypatch.undo()
    assert beat.exists(), "the grandchild started"
    time.sleep(1.0)
    size = beat.stat().st_size
    time.sleep(1.0)
    assert beat.stat().st_size == size, "the grandchild is still running"


def test_a_stop_signal_becomes_system_exit() -> None:
    import signal

    before = signal.getsignal(signal.SIGTERM)
    try:
        gate._exit_on_stop_signals()
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler)
        with pytest.raises(SystemExit) as stopped:
            handler(signal.SIGTERM, None)
        assert stopped.value.code == 128 + signal.SIGTERM
    finally:
        signal.signal(signal.SIGTERM, before)


def test_tests_that_fail_alone_are_deselected_from_the_narrowed_kill_test(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    (tmp_path / "test_whole.py").write_text(
        "def test_needs_the_whole_suite():\n    assert False\n\ndef test_fine():\n    pass\n",
        encoding="utf-8",
    )
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-n", "0"]
    narrowed = mutate_python._narrowed(command, ["test_ok.py", "test_whole.py"], tmp_path)
    assert narrowed == [
        *command,
        "test_ok.py",
        "test_whole.py",
        "--deselect",
        "test_whole.py::test_needs_the_whole_suite",
    ]


def test_a_narrowed_run_that_cannot_collect_falls_back_to_all(tmp_path: Path) -> None:
    (tmp_path / "test_broken.py").write_text("import no_such_module_111\n", encoding="utf-8")
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-n", "0"]
    assert mutate_python._narrowed(command, ["test_broken.py"], tmp_path) is None
