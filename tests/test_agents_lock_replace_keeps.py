"""#79: `lock --replace` rehashes only the files given and keeps the rest of the record;
`--remove` takes a file out, and says so."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import agents
from tests.test_agents_locks import (
    LOCKS_REL,
    OTHER_REL,
    OTHER_TEXT,
    TEST_REL,
    TEST_TEXT,
    record,
    run,
    write_repo,
)


def _paths(root: Path) -> dict[str, str]:
    files = record(root, "E03-T1")["files"]
    assert isinstance(files, list)
    return {f["path"]: f["sha256"] for f in files}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_replace_keeps_the_files_it_is_not_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_repo(tmp_path)
    assert run(root, monkeypatch, capsys, "lock", "E03-T1", TEST_REL, OTHER_REL)[0] == 0
    (root / TEST_REL).write_text(TEST_TEXT + "# fixed\n", encoding="utf-8", newline="\n")
    code, output = run(root, monkeypatch, capsys, "lock", "--replace", "E03-T1", TEST_REL)
    assert code == 0, output
    assert _paths(root) == {TEST_REL: _sha(TEST_TEXT + "# fixed\n"), OTHER_REL: _sha(OTHER_TEXT)}


def test_remove_takes_a_file_out_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_repo(tmp_path)
    assert run(root, monkeypatch, capsys, "lock", "E03-T1", TEST_REL, OTHER_REL)[0] == 0
    code, output = run(
        root, monkeypatch, capsys, "lock", "--replace", "--remove", OTHER_REL, "E03-T1"
    )
    assert code == 0, output
    assert "removed" in output and Path(OTHER_REL).name in output
    assert _paths(root) == {TEST_REL: _sha(TEST_TEXT)}


@pytest.mark.parametrize(
    "args",
    [
        ("lock", "--remove", OTHER_REL, "E03-T1", TEST_REL),  # no --replace
        ("lock", "--replace", "--remove", "tests/nope.py", "E03-T1"),  # not in the record
        ("lock", "--replace", "--remove", TEST_REL, "E03-T1"),  # would leave it empty
    ],
)
def test_bad_removes_are_refused_and_change_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: tuple[str, ...],
) -> None:
    root = write_repo(tmp_path)
    assert run(root, monkeypatch, capsys, "lock", "E03-T1", TEST_REL)[0] == 0
    before = (root / LOCKS_REL / "E03-T1.toml").read_bytes()
    code, output = run(root, monkeypatch, capsys, *args)
    assert code == 1, output
    assert (root / LOCKS_REL / "E03-T1.toml").read_bytes() == before
    assert agents.validate(root).locks.keys() == {TEST_REL}
