"""Adversary attacks on E31-T1's Python marker binding (trace_file, ADR 0054)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "evidence_attack", ROOT / ".factory/workflow/evidence.py"
)
assert _spec is not None and _spec.loader is not None
evidence = importlib.util.module_from_spec(_spec)
sys.modules["evidence_attack"] = evidence
_spec.loader.exec_module(evidence)


def trace(src: str) -> dict[str, list[str]]:
    acs: dict[str, list[str]] = evidence.trace_file("tests/test_x.py", src, "E31").acs
    return acs


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F9")
def test_docstring_after_leading_comment_binds() -> None:
    src = 'def test_a():\n    # setup note\n    """Checks E31-AC-05."""\n    assert True\n'
    assert trace(src).get("AC-05") == ["test_a"]


def test_async_test_docstring_binds() -> None:
    src = 'async def test_a():\n    """E31-AC-05"""\n'
    assert trace(src).get("AC-05") == ["test_a"]


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F11")
def test_fstring_mark_argument_binds() -> None:
    src = 'import pytest\n@pytest.mark.ac(f"E31-AC-02")\ndef test_a():\n    pass\n'
    assert trace(src).get("AC-02") == ["test_a"]


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F10")
def test_mark_on_fixture_does_not_bind_to_following_test() -> None:
    src = (
        "import pytest\n@pytest.mark.ac('E31-AC-02')\ndef helper():\n    pass\n\n"
        "def test_other():\n    pass\n"
    )
    assert trace(src).get("AC-02", []) != ["test_other"]


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F4")
def test_string_only_tag_in_untokenizable_file_not_listed() -> None:
    src = 'IDS = ["E31-AC-01"]\ndef test_a():\n    x = """unterminated\n'
    assert "AC-01" not in trace(src)


def test_plain_string_statement_after_docstring_ignored() -> None:
    src = 'def test_a():\n    """doc"""\n    "E31-AC-01"\n'
    assert "AC-01" not in trace(src)


def test_comment_marker_inside_string_ignored() -> None:
    src = 'X = "# E31-AC-06"\ndef test_a():\n    pass\n'
    assert "AC-06" not in trace(src)


def test_kit_copy_identical() -> None:
    a = (ROOT / ".factory/workflow/evidence.py").read_bytes()
    b = (ROOT / "kit/.factory/workflow/evidence.py").read_bytes()
    assert a == b
