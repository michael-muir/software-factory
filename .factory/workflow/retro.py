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
PROPOSED = re.compile(r"Retro pattern:\s*`([^`]+)`")


class BadConfig(Exception):
    """`.agentic/config.toml` has a `[retro]` value the scan can't use."""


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="retro.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan", help="list the failure kinds seen in several jobs")
    p_scan.add_argument("--json", action="store_true", help="each pattern with its evidence")
    p_scan.add_argument("--all", action="store_true", help="include proposed patterns")
    p_scan.add_argument("--root", default=".", help="the repo (default: the current folder)")
    p_scan.set_defaults(func=_cmd_scan)
    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
