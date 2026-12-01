"""Adversary attacks, second pass, on E31-T1's Python marker binding (ADR 0054)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "evidence_attack_r2", ROOT / ".factory/workflow/evidence.py"
)
assert _spec is not None and _spec.loader is not None
evidence = importlib.util.module_from_spec(_spec)
sys.modules["evidence_attack_r2"] = evidence
_spec.loader.exec_module(evidence)


def trace(src: str) -> dict[str, list[str]]:
    acs: dict[str, list[str]] = evidence.trace_file("tests/test_x.py", src, "E31").acs
    return acs


def test_mark_with_several_ids_binds_each() -> None:
    src = '@pytest.mark.ac("E31-AC-01", "E31-AC-02")\ndef test_a():\n    pass\n'
    assert trace(src) == {"AC-01": ["test_a"], "AC-02": ["test_a"]}


def test_mark_after_other_decorator_with_args_binds() -> None:
    src = (
        '@pytest.mark.parametrize("x", ["E31-AC-09"])\n'
        '@pytest.mark.ac("E31-AC-02")\ndef test_a(x):\n    pass\n'
    )
    assert trace(src) == {"AC-02": ["test_a"]}


def test_mark_via_imported_mark_binds() -> None:
    src = 'from pytest import mark\n@mark.ac("E31-AC-02")\ndef test_a():\n    pass\n'
    assert trace(src).get("AC-02") == ["test_a"]


def test_annotations_with_colons_do_not_hide_docstring() -> None:
    src = (
        "def test_a(f=lambda: {1: 2}, d: dict[str, int] = {}) -> dict[str, int]:\n"
        '    """E31-AC-05"""\n'
    )
    assert trace(src).get("AC-05") == ["test_a"]


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F12")
def test_string_expression_on_def_line_is_not_a_docstring() -> None:
    src = 'def test_a(): "E31-AC-01".lower()\n'
    assert "AC-01" not in trace(src)


@pytest.mark.xfail(strict=True, reason="E31-T1 finding F12")
def test_bytes_docstring_is_not_a_docstring() -> None:
    src = 'def test_a():\n    b"E31-AC-01"\n'
    assert "AC-01" not in trace(src)


def test_tests_count_ignores_defs_in_strings() -> None:
    src = 'X = "def test_fake(): pass"\ndef test_a():\n    pass\n'
    assert evidence.trace_file("tests/test_x.py", src, "E31").tests == 1


def test_crlf_and_bom_source_traces() -> None:
    src = "﻿# E31-AC-03\r\ndef test_a():\r\n    pass\r\n"
    assert trace(src).get("AC-03") == ["test_a"]


def test_bare_at_matmul_operator_is_harmless() -> None:
    src = "X = a @ b\n# E31-AC-03\ndef test_a():\n    pass\n"
    assert trace(src) == {"AC-03": ["test_a"]}
