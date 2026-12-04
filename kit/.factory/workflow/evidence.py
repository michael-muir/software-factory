"""Software Factory PR evidence drafter (E08, ADR 0025). Standard library only.

    python .factory/workflow/evidence.py [--root PATH] <task> --gate-report PATH [--out FILE]
    python .factory/workflow/evidence.py --summary REPORT

The first form drafts one task's PR body from the gate's JSON report (`gate.py --json-out`), the
task file, the epic's spec and the task's lock record. It never reruns the gate. The author
replaces each `TODO(author)` placeholder, then checks the body with `docs.py check-pr --strict`.
The second form prints the short Markdown summary CI writes to a job page.

Exit codes: 0 drafted, 1 refused input (a missing file, a report from a dirty tree, a tag the
spec doesn't have), 2 a usage error. `--summary` always exits 0.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import subprocess
import sys
import tokenize
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
DOCS_PATH = HERE / "docs.py"
GATE_PATH = HERE.parent / "gates" / "gate.py"
TODO = "TODO(author)"
TASK_ID = re.compile(r"(E\d+)-(T\d+)")
ISSUE = re.compile(r"^Issue: \[#(\d+)\]", re.MULTILINE)
SHORT_SHA = 12

# Files read by the TS/JS scanner (ADR 0054).
TS_SUFFIXES = frozenset((".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"))


class Refused(Exception):
    """Input the draft can't be built from (exit 1)."""


def _load(path: Path, name: str) -> ModuleType:
    """A sibling kit module, loaded under the name the gate uses (ADR 0016)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise Refused(f"evidence.py needs {path.name} at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


def _modules() -> tuple[Any, Any]:
    """(docs, gate): docs.py brings state.py with it."""
    for path in (DOCS_PATH, GATE_PATH):
        if not path.is_file():
            raise Refused(f"evidence.py needs {path} beside it")
    # Names of their own, so a gate that loaded another repo's docs.py can't swap them.
    return _load(DOCS_PATH, "factory_evidence_docs"), _load(GATE_PATH, "factory_evidence_gate")


# --- reading ------------------------------------------------------------------------------------


@dataclass
class Traced:
    """What one locked file holds: its test count, and per AC id the tests that carry its tag."""

    path: str
    tests: int = 0
    acs: dict[str, list[str]] = field(default_factory=dict)


def _python_markers(text: str) -> tuple[int, list[tuple[str, str | None]]] | None:
    """(test count, [(marker text, bound test or None)]) from Python tokens (ADR 0054).

    Markers are comments (bound to the next test), `@pytest.mark.ac(...)` string arguments
    (bound to the decorated test) and a test's docstring (bound to that test). None when the
    source doesn't tokenize.
    """
    try:
        tokens = [
            t
            for t in tokenize.generate_tokens(io.StringIO(text).readline)
            if t.type not in (tokenize.NL, tokenize.ENCODING)
        ]
    except (tokenize.TokenError, SyntaxError):
        return None
    tests: list[tuple[int, str]] = []  # (token index of the name, name)
    for i, tok in enumerate(tokens):
        prev = tokens[i - 1] if i else None
        if (
            tok.type == tokenize.NAME
            and tok.string.startswith("test_")
            and prev is not None
            and prev.type == tokenize.NAME
            and prev.string == "def"
        ):
            tests.append((i, tok.string))

    def next_test(index: int) -> str | None:
        return next((name for at, name in tests if at > index), None)

    markers: list[tuple[str, str | None]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type == tokenize.COMMENT:
            markers.append((tok.string, next_test(i)))
        elif tok.type == tokenize.OP and tok.string == "@":
            names: list[str] = []
            j = i + 1
            while j < len(tokens) and (tokens[j].type == tokenize.NAME or tokens[j].string == "."):
                if tokens[j].string != ".":
                    names.append(tokens[j].string)
                j += 1
            if names[-2:] == ["mark", "ac"] and j < len(tokens) and tokens[j].string == "(":
                depth, k = 0, j
                while k < len(tokens):
                    if tokens[k].string in "([{" and tokens[k].type == tokenize.OP:
                        depth += 1
                    elif tokens[k].string in ")]}" and tokens[k].type == tokenize.OP:
                        depth -= 1
                        if depth == 0:
                            break
                    elif tokens[k].type == tokenize.STRING:
                        markers.append((tokens[k].string, next_test(k)))
                    k += 1
                i = k
        i += 1
    for at, name in tests:
        # def NAME ( ... ) [-> ...] : NEWLINE INDENT STRING
        k = at + 1
        depth = 0
        while k < len(tokens):
            s = tokens[k]
            if s.type == tokenize.OP and s.string in "([{":
                depth += 1
            elif s.type == tokenize.OP and s.string in ")]}":
                depth -= 1
            elif s.type == tokenize.OP and s.string == ":" and depth == 0:
                break
            k += 1
        body = tokens[k + 1 : k + 4]
        kinds = [t.type for t in body]
        if kinds[:3] == [tokenize.NEWLINE, tokenize.INDENT, tokenize.STRING]:
            markers.append((body[2].string, name))
        elif kinds[:1] == [tokenize.STRING]:  # def test_x(): "doc"
            markers.append((body[0].string, name))
    return len(tests), markers


TS_STRING = "string"
TS_COMMENT = "comment"
TS_CODE = "code"
# test(, it.only(, and test.each([...])( whose first call holds no nested parentheses
TS_TEST_CALL = re.compile(r"(?<![\w$.])(?:test|it)(?:\.\w+)*(?:\s*\([^()]*\))?\s*\(\s*$")
# A / starts a regex literal, not a division, after one of these (or at the start of the file).
# Not after ++ or -- (a value ends there) or < (a JSX closing tag such as </p>).
TS_REGEX_AFTER = re.compile(
    r"(?:^|(?<!\+)\+|(?<!-)-|[(,=:\[!&|?{};*%>~^]|\b(?:return|typeof|case|in|of|void))\s*$"
)


def _ts_regex_end(text: str, start: int) -> int | None:
    """The index just past the regex literal opening at `start`, or None if it isn't one."""
    j, in_class = start + 1, False
    while j < len(text) and text[j] != "\n":
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            return j + 1
        j += 1
    return None


def _ts_lex(text: str) -> list[tuple[str, int, int]]:
    """(kind, start, end) spans of TS/JS source: strings, comments and the code between them.

    Knows '...', "...", `...` with ${...} nesting, // and /* */ comments, escapes, and regex
    literals (read as code, so a quote or /* in one opens nothing). JSX is read as code; a
    misread only drops or adds a tag, never raises.
    """
    spans: list[tuple[str, int, int]] = []
    braces: list[int] = []  # per open ${: the brace depth inside it
    n, i, code = len(text), 0, 0

    def flush(end: int) -> None:
        if end > code:
            spans.append((TS_CODE, code, end))

    def template(start: int) -> int:
        """Scan template text from `start` up to its closing ` or a ${; return the stop index."""
        j = start + 1  # past the opening ` or the closing }
        while j < n:
            if text[j] == "\\":
                j += 2
            elif text[j] == "`":
                spans.append((TS_STRING, start, j + 1))
                return j + 1
            elif text.startswith("${", j):
                spans.append((TS_STRING, start, j + 2))
                braces.append(0)
                return j + 2
            else:
                j += 1
        spans.append((TS_STRING, start, n))
        return n

    while i < n:
        c = text[i]
        if text.startswith("//", i):
            flush(i)
            end = text.find("\n", i)
            end = n if end < 0 else end
            spans.append((TS_COMMENT, i, end))
            i = code = end
        elif text.startswith("/*", i):
            flush(i)
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            spans.append((TS_COMMENT, i, end))
            i = code = end
        elif c == "/" and TS_REGEX_AFTER.search(text[max(0, i - 80) : i]):
            end_regex = _ts_regex_end(text, i)
            i = end_regex if end_regex is not None else i + 1
        elif c in "'\"":
            flush(i)
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            end = min(j + 1, n)
            spans.append((TS_STRING, i, end))
            i = code = end
        elif c == "`":
            flush(i)
            i = code = template(i)
        elif braces and c == "{":
            braces[-1] += 1
            i += 1
        elif braces and c == "}":
            if braces[-1]:
                braces[-1] -= 1
                i += 1
            else:
                braces.pop()
                flush(i)
                i = code = template(i)
        else:
            i += 1
    flush(n)
    return spans


def _ts_markers(text: str) -> tuple[int, list[tuple[str, str | None]]]:
    """(test count, [(marker text, bound test or None)]) from the TS/JS scanner (ADR 0054).

    Comments bind to the next test; the title string of `test(`/`it(` binds to that test.
    """
    spans = _ts_lex(text)
    tests: list[tuple[int, str]] = []  # (span index of the title, title)
    for k, (kind, start, end) in enumerate(spans):
        if kind != TS_STRING or text[start] not in "'\"`":
            continue
        before = spans[k - 1] if k else None
        if (
            before is None
            or before[0] != TS_CODE
            or not TS_TEST_CALL.search(text[before[1] : before[2]])
        ):
            continue
        if text[start] == "`" and not text[start + 1 : end].endswith("`"):
            continue  # a template with ${...} isn't a plain title
        tests.append((k, text[start + 1 : end - 1]))
    markers: list[tuple[str, str | None]] = []
    for k, (kind, start, end) in enumerate(spans):
        if kind == TS_COMMENT:
            markers.append((text[start:end], next((t for at, t in tests if at > k), None)))
    markers += [(title, title) for _, title in tests]
    return len(tests), markers


def trace_file(path: str, text: str, epic: str) -> Traced:
    """Bind each `<EPIC>-AC-nn` tag found in a marker to its test (ADR 0054).

    Python is read with `tokenize`: comments bind to the next test, `@pytest.mark.ac(...)` to the
    decorated test and a docstring to its test. TS/JS is read by a scanner: comments bind to the
    next test and the title of `test(`/`it(` to that test. Tags in other strings are ignored. A tag
    with no
    test after it, or in a stack with no known form, is listed under the file alone.
    """
    tag = re.compile(rf"(?<![\w-]){re.escape(epic)}-(AC-\d\d[a-z]?)(?![\w-])")
    suffix = Path(path).suffix.lower()
    read = _python_markers(text) if suffix == ".py" else None
    if suffix in TS_SUFFIXES:
        read = _ts_markers(text)
    if read is None:  # an unknown stack, or Python that doesn't tokenize: under the file alone
        traced = Traced(path)
        for match in tag.finditer(text):
            traced.acs.setdefault(match.group(1), [])
        return traced
    traced = Traced(path, tests=read[0])
    for marker, bound in read[1]:
        for match in tag.finditer(marker):
            names = traced.acs.setdefault(match.group(1), [])
            if bound is not None and bound not in names:
                names.append(bound)
    return traced


def _read_spec(root: Path, docs: Any, epic: str) -> tuple[list[str], str]:
    """(the spec's AC ids in order, its issue number)."""
    folder = root / "docs" / "specs"
    specs = sorted(folder.glob(f"{epic}-*.md")) if folder.is_dir() else []
    if len(specs) != 1:
        found = "no spec" if not specs else f"{len(specs)} specs"
        raise Refused(f"{found} for {epic} in docs/specs/ ({epic}-*.md)")
    rel = specs[0].relative_to(root).as_posix()
    text = specs[0].read_text(encoding="utf-8")
    issue = ISSUE.search(text)
    if issue is None:
        raise Refused(f"{rel}: no 'Issue: [#N]' line")
    return [ac for ac in docs.AC_ID.findall(text) if docs.AC_FORM.fullmatch(ac)], issue.group(1)


def _read_task(root: Path, state: Any, task: str) -> list[dict[str, object]]:
    """The task file's findings."""
    rel = f"{state.TASKS_REL}/{task}.md"
    path = root / rel
    if not path.is_file():
        raise Refused(f"no task file {rel} for {task}")
    parsed = state.parse(path.read_text(encoding="utf-8"))
    if isinstance(parsed, str):
        raise Refused(f"{rel}: {parsed}")
    findings = parsed[0].get("findings", [])
    return [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []


def _read_report(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refused(f"no gate report {path}") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Refused(f"{path}: not a gate JSON report: {exc}") from None
    if not isinstance(data, dict):
        raise Refused(f"{path}: not a gate JSON report")
    return data


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


@dataclass
class Locked:
    record: str
    commit: str  # "" when the record isn't committed
    files: list[Traced]


def _read_locks(root: Path, task: str, epic: str) -> Locked | None:
    rel = f".agentic/locks/{task}.toml"
    path = root / rel
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise Refused(f"{rel}: invalid TOML: {exc}") from None
    entries = data.get("files", [])
    paths = [str(e["path"]) for e in entries if isinstance(e, dict) and "path" in e]
    files: list[Traced] = []
    for file in paths:
        target = root / file
        if not target.is_file():
            raise Refused(f"{rel} locks {file}, which does not exist")
        try:
            text = target.read_bytes().decode("utf-8")
        except UnicodeDecodeError:  # a binary fixture, such as a .sqlite file: no tags (#92)
            text = ""
        files.append(trace_file(file, text, epic))
    return Locked(rel, _git(root, "log", "-1", "--format=%h", "--", rel), files)


# --- rendering ----------------------------------------------------------------------------------


def _took(seconds: object) -> str | None:
    return f"{seconds:.2f} s" if isinstance(seconds, int | float) else None


def summary_line(report: Any) -> str:
    """The verdict, the commit, the locks and docs lines, and each check with its time."""
    if report.commit is None:
        where = "with no commit"
    else:
        where = f"on `{report.commit[:SHORT_SHA]}`"
        if report.dirty:
            where += " (uncommitted changes)"
    text = report.to_text().split("\n")
    parts = [f"**{report.verdict.upper()}** {where}"]
    parts += [line for line in text if line.startswith(("Locks: ", "Docs: "))]
    for r in report.results:
        took = _took(r.duration_s)
        parts.append(f"{r.profile} {r.check} {r.status}" + (f" {took}" if took else ""))
    return " · ".join(parts)


def _join(items: Sequence[str]) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def covers(ids: Sequence[str], order: Sequence[str]) -> str:
    """`**AC-01** to **AC-03** and **AC-05**`: runs of three or more in spec order as a range."""
    index = sorted(order.index(ac) for ac in ids)
    runs: list[list[int]] = []
    for i in index:
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    items: list[str] = []
    for run in runs:
        if len(run) >= 3:
            items.append(f"**{order[run[0]]}** to **{order[run[-1]]}**")
        else:
            items += [f"**{order[i]}**" for i in run]
    return _join(items)


def _trace_lines(ac: str, files: list[Traced]) -> list[str]:
    def entry(traced: Traced) -> str:
        names = traced.acs[ac]
        listed = ", ".join(f"`{name}`" for name in names)
        return f"`{traced.path}`" + (f": {listed}" if names else "")

    holders = [traced for traced in files if ac in traced.acs]
    if len(holders) == 1:
        return [f"- **{ac}** {entry(holders[0])}"]
    return [f"- **{ac}**", *(f"  - {entry(traced)}" for traced in holders)]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _fence(text: str) -> str:
    runs = [len(run) for run in re.findall(r"`{3,}", text)]
    return "`" * max([3, *(n + 1 for n in runs)])


def draft(root: Path, task: str, report_path: Path) -> str:
    """The PR body for one task (spec AC-03 to AC-08)."""
    docs, gate = _modules()
    named = TASK_ID.fullmatch(task)
    if named is None:
        raise Refused(f"task {task} does not name an epic: expected <EPIC>-Tn, such as E08-T2")
    epic, slice_ = named.groups()
    findings = _read_task(root, docs.state, task)
    order, issue = _read_spec(root, docs, epic)
    data = _read_report(report_path)
    try:
        report = gate.Report.from_json(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise Refused(f"{report_path}: not a gate JSON report: {exc}") from None
    if report.commit is None:
        raise Refused(f"{report_path}: the gate ran with no commit, so it proves none")
    if report.dirty:
        raise Refused(
            f"{report_path}: the gate ran on {report.commit[:SHORT_SHA]} with uncommitted changes,"
            " so it proves no commit. Commit, rerun the gate with --json-out, and draft again"
        )
    locked = _read_locks(root, task, epic)

    files = locked.files if locked else []
    for file in files:
        for ac in file.acs:
            if ac not in order:
                raise Refused(f"{file.path}: {epic}-{ac} is not in the {epic} spec")
    ids = [ac for ac in order if any(ac in file.acs for file in files)]

    what = covers(ids, order) if ids else f"{TODO}: the ACs it covers"
    lines = [
        f"{epic}/{slice_}: {TODO}: what this PR delivers. Covers {epic} {what}. Refs #{issue}.",
        "",
        "## What changes",
        "",
        f"- {TODO}: what each change does, and why.",
        "",
        "## Acceptance criteria",
        "",
    ]
    if ids:
        for ac in ids:
            lines += _trace_lines(ac, files)
    else:
        lines.append(f"- {TODO}: each **AC-nn** and the tests that prove it.")
    lines += ["", "## Tests", ""]
    if locked is None:
        lines.append("No locked tests.")
    else:
        tests = sum(traced.tests for traced in locked.files)
        lines.append(
            f"{_plural(tests, 'test')} in {_plural(len(locked.files), 'file')},"
            f" locked in `{locked.record}` ({locked.commit or 'not committed'})."
        )
    text = report.to_text()
    fence = _fence(text)
    line = summary_line(report)
    pid = docs.patch_id(root, report.commit)  # ADR 0027: a clean rebase still matches
    if pid:
        shown = f"on `{report.commit[:SHORT_SHA]}`"
        line = line.replace(shown, f"{shown} (patch-id `{pid}`)", 1)
    lines += [
        "",
        "## Gate evidence",
        "",
        line,
        "",
        "<details><summary>Full gate report</summary>",
        "",
        f"{fence}text",
        text,
        fence,
        "",
        "</details>",
        "",
        "## Findings",
        "",
    ]
    if findings:
        lines += [
            f"- {f.get('id')} [{f.get('severity')}] ({f.get('status')}) "
            + (f"{f.get('rule')} " if f.get("rule") else "")
            + f"{f.get('summary')}"
            for f in findings
        ]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def summary(report_path: Path) -> str:
    """CI's job summary: the summary line and a table of checks, or `No gate report.`"""
    try:
        _, gate = _modules()
        report = gate.Report.from_json(_read_report(report_path))
        rows = [
            f"| {r.profile} | {r.check} | {r.status} | {_took(r.duration_s) or '-'} |"
            for r in report.results
        ]
        head = [summary_line(report), "", "| Profile | Check | Status | Time |"]
        return "\n".join([*head, "| --- | --- | --- | --- |", *rows]) + "\n"
    except (Refused, KeyError, TypeError, ValueError, AttributeError):
        return "No gate report.\n"


# --- entry point --------------------------------------------------------------------------------


def _emit(text: str) -> None:
    """Print with LF line endings on every OS (spec AC-03)."""
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        return
    sys.stdout.flush()
    buffer.write(text.encode("utf-8"))
    buffer.flush()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evidence.py", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--root", help="repository root (default: the nearest folder holding .agentic/)"
    )
    parser.add_argument("task", nargs="?", help="the task to draft for, such as E08-T2")
    parser.add_argument("--gate-report", metavar="PATH", help="the gate's JSON report")
    parser.add_argument("--out", metavar="FILE", help="write the body to FILE, not stdout")
    parser.add_argument(
        "--summary", metavar="REPORT", help="print a job-page summary of a gate JSON report"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
        if args.summary is not None:
            if args.task or args.gate_report or args.out:
                parser.error("--summary takes no task, --gate-report or --out")
        elif not args.task or not args.gate_report:
            parser.error("give a task and --gate-report PATH, or --summary REPORT")
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if args.summary is not None:
        _emit(summary(Path(args.summary)))
        return 0
    try:
        docs, _ = _modules()
        root = Path(args.root).resolve() if args.root else docs.state.find_root(Path.cwd())
        body = draft(root, args.task, Path(args.gate_report))
    except Refused as exc:
        print(f"evidence: {exc}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).write_text(body, encoding="utf-8", newline="\n")
        print(f"evidence: wrote {args.out}", file=sys.stderr)
    else:
        _emit(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
