"""Regressions for two Unicode crashes.

#92: evidence.py reads a binary file in a lock record. #91: gate.py prints on a cp1252 console.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

import evidence
import gate


def test_a_binary_file_in_a_lock_record_is_counted_without_tags(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "index-v0.sqlite").write_bytes(b"SQLite format 3\x00\xff\xfe\x80")
    (tmp_path / "tests" / "test_w.py").write_text(
        'import pytest\n@pytest.mark.ac("E42-AC-01")\ndef test_w():\n    pass\n', encoding="utf-8"
    )
    locks = tmp_path / ".agentic" / "locks"
    locks.mkdir(parents=True)
    (locks / "E42-T1.toml").write_text(
        '[[files]]\npath = "tests/index-v0.sqlite"\n\n[[files]]\npath = "tests/test_w.py"\n',
        encoding="utf-8",
    )
    locked = evidence._read_locks(tmp_path, "E42-T1", "E42")
    assert locked is not None
    by_path = {f.path: f.acs for f in locked.files}
    assert by_path == {"tests/index-v0.sqlite": {}, "tests/test_w.py": {"AC-01": ["test_w"]}}


def test_the_report_prints_on_a_console_that_cannot_encode_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    gate._print_safely("FAILED ✗ 漢字 done")
    console.flush()
    assert raw.getvalue().decode("cp1252").splitlines() == ["FAILED ? ?? done"]
