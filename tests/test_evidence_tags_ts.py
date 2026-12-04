"""E31/T2: `trace_file` reads TS/JS test files with a small scanner that tells strings, template
literals and comments apart. Tags bind from comments (to the next test) and from the title of
`test(`/`it(` (to that test). Tags in any other string bind to nothing (ADR 0054). The kit registers
the `ac` pytest mark, and `evidence.py` stays standard library only, lint-clean and identical to its
kit copy.

Covers E31 AC-04, AC-09, and the TS/JS half of AC-03 and AC-06. Expectations come from the E31 spec
and design note, not from the implementation. The inline fixtures use a made-up epic, E42, so that
drafting E31's own PRs doesn't trace the tags these fixtures hold.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

import evidence
from tests._ac import REPO_ROOT

EPIC = "E42"
PATH = "tests/widgets.test.ts"
SOURCE = REPO_ROOT / ".factory" / "workflow" / "evidence.py"
KIT_COPY = REPO_ROOT / "kit" / ".factory" / "workflow" / "evidence.py"


def trace(source: str, path: str = PATH) -> dict[str, list[str]]:
    return evidence.trace_file(path, source, EPIC).acs


# --- AC-04: titles bind, other strings don't ---------------------------------------------------


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_test_title_binds_to_that_test() -> None:
    source = (
        'test("adds a widget E42-AC-01", () => {\n'
        "  expect(1).toBe(1);\n"
        "});\n"
        "\n"
        "it('counts widgets (E42-AC-02)', () => {});\n"
        "\n"
        "test(`removes a widget E42-AC-03`, async () => {});\n"
    )
    acs = trace(source)
    assert acs["AC-01"] == ["adds a widget E42-AC-01"]
    assert acs["AC-02"] == ["counts widgets (E42-AC-02)"]
    assert acs["AC-03"] == ["removes a widget E42-AC-03"]


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_modified_test_title_binds_to_that_test() -> None:
    source = "test.only('renames a widget E42-AC-01', () => {});\nit.skip(\"later\", () => {});\n"
    traced = evidence.trace_file(PATH, source, EPIC)
    assert traced.acs["AC-01"] == ["renames a widget E42-AC-01"]
    assert traced.tests == 2


@pytest.mark.ac("E31-AC-04")
@pytest.mark.parametrize("path", ["tests/widgets.test.js", "src/widgets.spec.tsx", "a.test.mjs"])
def test_titles_bind_in_every_ts_js_extension(path: str) -> None:
    source = 'it("adds E42-AC-01", () => {});\n'
    assert trace(source, path)["AC-01"] == ["adds E42-AC-01"]


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_module_level_string_binds_to_no_test() -> None:
    source = (
        "const COVERED = [\"E42-AC-01\", 'E42-AC-02'];\n"
        "const NOTE = `see E42-AC-03`;\n"
        "\n"
        'test("coverage", () => {\n'
        "  expect(COVERED).toBeTruthy();\n"
        "});\n"
    )
    acs = trace(source)
    for ac in ("AC-01", "AC-02", "AC-03"):
        assert acs.get(ac, []) == [], ac


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_string_inside_a_test_body_binds_to_no_test() -> None:
    source = (
        'test("first", () => {\n'
        '  expect(id).toBe("E42-AC-01");\n'
        "  expect(`${id}`).toBe(`E42-AC-02`);\n"
        "});\n"
        "\n"
        'test("second", () => {});\n'
    )
    acs = trace(source)
    assert acs.get("AC-01", []) == []
    assert acs.get("AC-02", []) == []


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_describe_title_or_another_call_binds_to_no_test() -> None:
    source = (
        'describe("widgets E42-AC-01", () => {\n'
        '  beforeEach(() => setup("E42-AC-02"));\n'
        '  test("adds", () => {});\n'
        "});\n"
    )
    acs = trace(source)
    assert acs.get("AC-01", []) == []
    assert acs.get("AC-02", []) == []


@pytest.mark.ac("E31-AC-04")
def test_tag_in_a_later_argument_of_test_is_not_its_title() -> None:
    source = 'test("adds", () => {\n  run("E42-AC-01");\n});\n'
    assert trace(source).get("AC-01", []) == []


# --- AC-03 (TS/JS half): comments bind to the next test -----------------------------------------


@pytest.mark.ac("E31-AC-03")
def test_ts_line_and_block_comments_bind_to_the_next_test() -> None:
    source = (
        "// E42-AC-01\n"
        'test("adds", () => {});\n'
        "\n"
        "/*\n"
        " * Covers E42-AC-02.\n"
        " */\n"
        'it("counts", () => {\n'
        "  expect(1).toBe(1); // E42-AC-03\n"
        "});\n"
        "\n"
        'test("removes", () => {});\n'
    )
    acs = trace(source)
    assert acs["AC-01"] == ["adds"]
    assert acs["AC-02"] == ["counts"]
    assert acs["AC-03"] == ["removes"]


@pytest.mark.ac("E31-AC-03")
def test_ts_comment_with_no_test_after_it_is_listed_under_the_file() -> None:
    source = 'test("adds", () => {});\n// E42-AC-01\n'
    traced = evidence.trace_file(PATH, source, EPIC)
    assert traced.acs == {"AC-01": []}
    assert traced.tests == 1


@pytest.mark.ac("E31-AC-03")
def test_a_quote_inside_a_ts_comment_does_not_open_a_string() -> None:
    source = (
        "// it's the widget case, E42-AC-01\n"
        'test("adds", () => {});\n'
        "/* don't forget E42-AC-02 */\n"
        'test("counts", () => {});\n'
    )
    acs = trace(source)
    assert acs["AC-01"] == ["adds"]
    assert acs["AC-02"] == ["counts"]


# --- AC-06 (TS/JS half): comment-like text in a string is a string ------------------------------


@pytest.mark.ac("E31-AC-06")
def test_comment_marker_inside_a_ts_string_is_a_string() -> None:
    source = (
        'const A = "// E42-AC-01";\n'
        "const B = '/* E42-AC-02 */';\n"
        "const C = `\n"
        "// E42-AC-03\n"
        "`;\n"
        'const D = "say \\"// E42-AC-04\\"";\n'
        "\n"
        'test("header", () => {});\n'
    )
    acs = trace(source)
    for ac in ("AC-01", "AC-02", "AC-03", "AC-04"):
        assert acs.get(ac, []) == [], ac


@pytest.mark.ac("E31-AC-06")
def test_test_call_text_inside_a_template_literal_is_a_string() -> None:
    source = (
        "const FIXTURE = `\n"
        'test("inner E42-AC-01", () => {});\n'
        "`;\n"
        "\n"
        'test("outer", () => {\n'
        "  expect(FIXTURE).toBeTruthy();\n"
        "});\n"
    )
    traced = evidence.trace_file(PATH, source, EPIC)
    assert traced.acs.get("AC-01", []) == []
    assert traced.tests == 1


@pytest.mark.ac("E31-AC-06")
def test_a_comment_after_a_string_holding_a_slash_still_binds() -> None:
    source = 'const URL = "http://example.com"; // E42-AC-01\ntest("fetches", () => {});\n'
    assert trace(source)["AC-01"] == ["fetches"]


# --- AC-09: hygiene, the ac mark and kit parity -------------------------------------------------


def _foreign_imports(text: str) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
    return sorted({n.split(".")[0] for n in names} - set(sys.stdlib_module_names))


@pytest.mark.ac("E31-AC-09")
@pytest.mark.parametrize("path", [SOURCE, KIT_COPY], ids=["factory", "kit"])
def test_evidence_py_imports_only_the_standard_library(path: Path) -> None:
    assert _foreign_imports(path.read_text(encoding="utf-8")) == []


@pytest.mark.ac("E31-AC-09")
def test_kit_copy_of_evidence_py_is_identical() -> None:
    assert KIT_COPY.read_bytes() == SOURCE.read_bytes()


PLUGIN = ".factory/gates/tools/pytest_ac.py"
TAGGED_TEST = """\
import pytest


@pytest.mark.ac("E01-AC-01")
def test_tagged() -> None:
    pass
"""


def _installed(tmp_path: Path) -> Path:
    """The kit's files as the installer writes them (load_kit), in a fresh folder."""
    from factory_installer.kit import load_kit

    target = tmp_path / "target"
    for rel, data in load_kit().files.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return target


@pytest.mark.ac("E31-AC-09")
def test_the_installed_kit_registers_the_ac_mark_for_the_tests_check(tmp_path: Path) -> None:
    target = _installed(tmp_path)
    assert (target / PLUGIN).is_file(), "the installer doesn't install the ac plugin"
    profile = (target / ".factory/gates/profiles/python.toml").read_text(encoding="utf-8")
    assert f'"{PLUGIN}"' in profile, "the python profile's tests check doesn't load the plugin"
    (target / "test_tagged.py").write_text(TAGGED_TEST, encoding="utf-8")
    argv = [sys.executable, str(target / PLUGIN), "-q", "-p", "no:cacheprovider"]
    argv += ["-p", "no:xdist", "--strict-markers", "-W", "error", "test_tagged.py"]
    run = subprocess.run(argv, cwd=target, capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stdout + run.stderr


def _tool(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    if importlib.util.find_spec(module) is None:
        pytest.skip(f"{module} is not installed")
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.slow
@pytest.mark.ac("E31-AC-09")
@pytest.mark.parametrize(
    "args",
    [
        ("ruff", "check"),
        ("ruff", "format", "--check"),
        ("mypy", "--strict"),
    ],
    ids=["ruff", "ruff-format", "mypy-strict"],
)
def test_evidence_py_passes_ruff_format_and_mypy_strict(args: tuple[str, ...]) -> None:
    done = _tool(*args, str(SOURCE))
    assert done.returncode == 0, done.stdout + done.stderr
