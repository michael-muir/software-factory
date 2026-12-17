#!/usr/bin/env python3
"""Find failures that recur across jobs (E28, ADR 0055).

`scan` reads E13's job summaries, `<git-common-dir>/factory/work/*.summary.toml`, and the specs
in `docs/specs`. It turns each failure into a kind: `rule:<id>` for a finding that cites a
standards rule, `check:<profile>/<check>` for a failed gate check and `stop:<stage>` for a stop.
A kind seen in at least `retro.min_jobs` different jobs is a pattern. A pattern is proposed once
a spec names it in a line `Retro pattern: \\`<kind>\\``. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_MIN_JOBS = 2
EPIC_ID = re.compile(r"E\d{2,}")
PROPOSED = re.compile(r"Retro pattern:\s*`([^`]+)`")


class BadConfig(Exception):
    """`.agentic/config.toml` has a `[retro]` value the scan can't use."""


class Refused(Exception):
    """`draft` won't write: the kind isn't a pattern, or the epic or file already exists."""


@dataclass(frozen=True)
class Settings:
    min_jobs: int = DEFAULT_MIN_JOBS


@dataclass
class Pattern:
    kind: str
    jobs: list[str]
    evidence: list[dict[str, str]]
    proposed: bool = False


@dataclass
class Report:
    patterns: list[Pattern] = field(default_factory=list)
    unclassified: list[dict[str, str]] = field(default_factory=list)


def load_settings(root: Path) -> Settings:
    """`[retro]` from `.agentic/config.toml`; the defaults when there's none."""
    path = root / ".agentic" / "config.toml"
    if not path.is_file():
        return Settings()
    try:
        section = tomllib.loads(path.read_text(encoding="utf-8")).get("retro", {})
    except tomllib.TOMLDecodeError as exc:
        raise BadConfig(f"{path}: invalid TOML: {exc}") from exc
    if not isinstance(section, dict):
        raise BadConfig("retro must be a table")
    value = section.get("min_jobs", DEFAULT_MIN_JOBS)
    if isinstance(value, bool) or not isinstance(value, int) or value < 2:
        raise BadConfig(f"retro.min_jobs must be a whole number, 2 or more (got {value!r})")
    return Settings(min_jobs=value)


def _work_dir(root: Path) -> Path:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return root / ".git" / "factory" / "work"
    return Path(out) / "factory" / "work"


def _summaries(root: Path) -> list[dict[str, Any]]:
    work = _work_dir(root)
    found = []
    for path in sorted(work.glob("*.summary.toml")) if work.is_dir() else []:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        data.setdefault("job", path.name.removesuffix(".summary.toml"))
        found.append(data)
    return found


def _tables(data: dict[str, Any], name: str) -> list[dict[str, Any]]:
    value = data.get(name, [])
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _proposed(root: Path) -> set[str]:
    specs = root / "docs" / "specs"
    kinds: set[str] = set()
    for path in sorted(specs.glob("*.md")) if specs.is_dir() else []:
        kinds |= set(PROPOSED.findall(path.read_text(encoding="utf-8")))
    return kinds


def scan(root: Path, settings: Settings | None = None) -> Report:
    """Every kind seen in at least `min_jobs` jobs, with its evidence, sorted by kind."""
    settings = settings or load_settings(root)
    seen: dict[str, list[dict[str, str]]] = {}
    report = Report()

    def add(kind: str, job: str, task: object, detail: object) -> None:
        seen.setdefault(kind, []).append({"job": job, "task": str(task), "detail": str(detail)})

    for data in _summaries(root):
        job = str(data["job"])
        for finding in _tables(data, "findings"):
            if finding.get("rule"):
                add(f"rule:{finding['rule']}", job, finding.get("task", ""), finding.get("id", ""))
            else:
                report.unclassified.append(
                    {
                        "job": job,
                        "task": str(finding.get("task", "")),
                        "id": str(finding.get("id", "")),
                        "title": str(finding.get("title", "")),
                    }
                )
        for gate in _tables(data, "gates"):
            for check in gate.get("failed", []) or []:
                add(f"check:{check}", job, gate.get("task", ""), gate.get("commit", ""))
        for stop in _tables(data, "stops"):
            add(f"stop:{stop.get('stage', '')}", job, stop.get("task", ""), stop.get("reason", ""))

    proposed = _proposed(root)
    for kind in sorted(seen):
        evidence = seen[kind]
        jobs = sorted({e["job"] for e in evidence})
        if len(jobs) >= settings.min_jobs:
            report.patterns.append(Pattern(kind, jobs, evidence, kind in proposed))
    return report


def _slug(kind: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", kind.lower()).strip("-")


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _draft_text(kind: str, epic: str, pattern: Pattern) -> str:
    rows = "\n".join(
        f"| {_cell(e['job'])} | {_cell(e['task'])} | {_cell(e['detail'])} |"
        for e in pattern.evidence
    )
    jobs = len(pattern.jobs)
    return f"""# {epic} · Retro: `{kind}` — Spec

Issue: none yet · Milestone: none · Depends on: none
Status: **Draft, awaiting product owner approval** · Next: the retro agent fills in the proposal

Retro pattern: `{kind}`

## Goal

The failure `{kind}` recurred in {jobs} jobs. Propose the cheapest check, standards rule, template
field or skill step that would have caught it. Done when the proposal is approved or closed.

## Evidence

| Job | Task | Detail |
| --- | ---- | ------ |
{rows}

## Decisions in force

| Topic    | Decision                                           |
| -------- | -------------------------------------------------- |
| Proposal | None yet: a retro proposal awaiting the product owner |

## In scope

- The cheapest change that would have caught `{kind}`.

## Out of scope

- Changing gates, standards or templates before this spec is approved.

## Acceptance criteria

- **AC-01** To fill in: a statement a test can check, which fails on the evidence above.

## Assumptions (to confirm with approval)

1. The evidence above is the same failure each time.
"""


def draft(root: Path, kind: str, epic: str) -> Path:
    """Write `docs/specs/<epic>-retro-<slug>.md`, a Draft spec citing every occurrence."""
    if not EPIC_ID.fullmatch(epic):
        raise Refused(f"{epic!r} is not an epic id (E##)")
    pattern = next((p for p in scan(root).patterns if p.kind == kind), None)
    if pattern is None:
        raise Refused(f"{kind} is not a current pattern; run retro.py scan --all")
    specs = root / "docs" / "specs"
    taken = sorted(specs.glob(f"{epic}-*.md")) if specs.is_dir() else []
    if taken:
        raise Refused(f"{epic} already has a spec: {taken[0].name}")
    path = specs / f"{epic}-retro-{_slug(kind)}.md"
    if path.exists():
        raise Refused(f"{path} already exists")
    specs.mkdir(parents=True, exist_ok=True)
    path.write_text(_draft_text(kind, epic, pattern), encoding="utf-8")
    return path


def _cmd_scan(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        report = scan(root)
    except BadConfig as exc:
        print(f"retro: {exc}", file=sys.stderr)
        return 2
    patterns = [p for p in report.patterns if args.all or not p.proposed]
    if args.json:
        out = {"patterns": [asdict(p) for p in patterns], "unclassified": report.unclassified}
        print(json.dumps(out, indent=2))
        return 0
    for p in patterns:
        mark = " (proposed)" if p.proposed else ""
        print(f"{p.kind}  {len(p.jobs)} jobs  {', '.join(p.jobs)}{mark}")
    return 0


def _cmd_draft(args: argparse.Namespace) -> int:
    try:
        path = draft(Path(args.root), args.kind, args.epic)
    except (BadConfig, Refused) as exc:
        print(f"retro: {exc}", file=sys.stderr)
        return 2
    print(path)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="retro.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan", help="list the failure kinds seen in several jobs")
    p_scan.add_argument("--json", action="store_true", help="each pattern with its evidence")
    p_scan.add_argument("--all", action="store_true", help="include proposed patterns")
    p_scan.add_argument("--root", default=".", help="the repo (default: the current folder)")
    p_scan.set_defaults(func=_cmd_scan)
    p_draft = sub.add_parser("draft", help="write a Draft spec for one pattern")
    p_draft.add_argument("kind", help="the pattern's kind, as scan prints it")
    p_draft.add_argument("--epic", required=True, help="the new epic id, e.g. E40")
    p_draft.add_argument("--root", default=".", help="the repo (default: the current folder)")
    p_draft.set_defaults(func=_cmd_draft)
    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
