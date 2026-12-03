"""Adversary attacks on the E31-T2 TS/JS scanner in `trace_file` (E31 AC-03, AC-04).

Fixtures use a made-up epic, E42, so E31's own PR drafts don't trace them.
"""

from __future__ import annotations

import evidence

EPIC = "E42"
PATH = "tests/widgets.test.ts"


def trace(source: str) -> dict[str, list[str]]:
    return evidence.trace_file(PATH, source, EPIC).acs


def test_regex_literal_with_backtick_does_not_swallow_later_tests() -> None:
    source = (
        "const tick = /`/;\n"
        'test("E42-AC-01 first", () => {});\n'
        "// E42-AC-02\n"
        'test("second", () => {});\n'
    )
    assert trace(source) == {"AC-01": ["E42-AC-01 first"], "AC-02": ["second"]}


def test_regex_literal_with_slash_star_does_not_open_a_comment() -> None:
    source = (
        "const glob = /a\\/*/;\n"
        'test("E42-AC-01 first", () => {});\n'
        "// E42-AC-02\n"
        'test("second", () => {});\n'
    )
    assert trace(source) == {"AC-01": ["E42-AC-01 first"], "AC-02": ["second"]}


def test_title_of_test_each_binds_to_that_test() -> None:
    source = 'test.each([1, 2])("E42-AC-01 works for %i", (n) => {});\n'
    assert trace(source) == {"AC-01": ["E42-AC-01 works for %i"]}
