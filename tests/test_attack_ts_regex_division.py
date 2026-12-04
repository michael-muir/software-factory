"""Adversary attacks on the E31-T2 regex-literal heuristic in the TS/JS scanner (E31 AC-04).

Fixtures use a made-up epic, E42, so E31's own PR drafts don't trace them.
"""

from __future__ import annotations

import evidence


def trace(path: str, source: str) -> dict[str, list[str]]:
    return evidence.trace_file(path, source, "E42").acs


def test_jsx_closing_tag_does_not_swallow_a_trailing_comment() -> None:
    source = 'render(<p>hi</p>); // E42-AC-01\ntest("renders", () => {});\n'
    assert trace("tests/p.test.tsx", source) == {"AC-01": ["renders"]}


def test_division_after_postfix_increment_does_not_swallow_a_comment() -> None:
    source = 'let n = 4; const half = n++ / 2; // E42-AC-01\ntest("halves", () => {});\n'
    assert trace("tests/h.test.ts", source) == {"AC-01": ["halves"]}


def test_plain_division_keeps_later_tags() -> None:
    source = 'const r = (a) / 2; // E42-AC-01\ntest("divides", () => {});\n'
    assert trace("tests/d.test.ts", source) == {"AC-01": ["divides"]}


def test_regex_after_return_keeps_later_tags() -> None:
    source = 'function f() { return /`\'"/.test(s); }\n// E42-AC-01\ntest("quotes", () => {});\n'
    assert trace("tests/q.test.ts", source) == {"AC-01": ["quotes"]}
