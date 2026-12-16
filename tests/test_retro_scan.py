"""E28-T2: `retro.py scan` groups failures from job summaries into kinds and patterns."""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
RETRO = ROOT / "kit" / ".factory" / "workflow" / "retro.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("retro_under_test", RETRO)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["retro_under_test"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    (tmp_path / "docs" / "specs").mkdir(parents=True)
    (tmp_path / ".agentic").mkdir()
    return tmp_path


def _q(value: str) -> str:
    return json.dumps(value)


def _summary(
    repo: Path,
    job: str,
    *,
    failed: list[tuple[str, str, list[str]]] = (),  # type: ignore[assignment]
    findings: list[dict[str, str]] = (),  # type: ignore[assignment]
    stops: list[tuple[str, str, str]] = (),  # type: ignore[assignment]
) -> None:
    lines = ["version = 1", f"job = {_q(job)}", 'epic = "E99"', 'status = "done"', ""]
    for task, commit, checks in failed:
        lines += [
            "[[gates]]",
            f"task = {_q(task)}",
            f"commit = {_q(commit)}",
            'verdict = "fail"',
            "failed = [" + ", ".join(_q(c) for c in checks) + "]",
            "",
        ]
    for finding in findings:
        lines.append("[[findings]]")
        lines += [f"{k} = {_q(v)}" for k, v in finding.items()]
        lines.append("")
    for stage, task, reason in stops:
        lines += [
            "[[stops]]",
            f"stage = {_q(stage)}",
            f"task = {_q(task)}",
            f"reason = {_q(reason)}",
            "",
        ]
    work = repo / ".git" / "factory" / "work"
    work.mkdir(parents=True, exist_ok=True)
    (work / f"{job}.summary.toml").write_text("\n".join(lines), encoding="utf-8")


def _kinds(report: Any) -> dict[str, Any]:
    return {p.kind: p for p in report.patterns}


@pytest.mark.ac("E28-AC-03")
def test_kinds_seen_in_two_jobs_are_patterns(repo: Path) -> None:
    retro = _load()
    _summary(
        repo,
        "J-1",
        failed=[("E99-T1", "aaa", ["python/tests"])],
        findings=[{"task": "E99-T1", "id": "F-1", "rule": "PY-001", "title": "x"}],
        stops=[("gate", "E99-T1", "red twice")],
    )
    _summary(
        repo,
        "J-2",
        failed=[("E99-T2", "bbb", ["python/tests", "python/lint"])],
        findings=[{"task": "E99-T2", "id": "F-9", "rule": "PY-001", "title": "y"}],
        stops=[("gate", "E99-T2", "time cap")],
    )
    kinds = _kinds(retro.scan(repo))
    assert set(kinds) == {"check:python/tests", "rule:PY-001", "stop:gate"}
    assert kinds["check:python/tests"].jobs == ["J-1", "J-2"]


@pytest.mark.ac("E28-AC-03")
def test_a_kind_repeated_in_one_job_is_not_a_pattern(repo: Path) -> None:
    retro = _load()
    _summary(
        repo,
        "J-1",
        failed=[("E99-T1", "a1", ["python/tests"]), ("E99-T1", "a2", ["python/tests"])],
    )
    _summary(repo, "J-2", failed=[("E99-T2", "b1", ["python/types"])])
    assert retro.scan(repo).patterns == []


@pytest.mark.ac("E28-AC-03")
def test_summaries_without_new_tables_still_count_findings(repo: Path) -> None:
    retro = _load()
    for job in ("J-1", "J-2"):
        _summary(repo, job, findings=[{"task": "T", "id": "F-1", "rule": "TS-002"}])
    assert list(_kinds(retro.scan(repo))) == ["rule:TS-002"]


@pytest.mark.ac("E28-AC-04")
def test_scan_prints_one_line_per_pattern(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    retro = _load()
    _summary(repo, "J-1", failed=[("T1", "a", ["python/tests"])])
    _summary(repo, "J-2", failed=[("T2", "b", ["python/tests"])])
    assert retro.main(["scan", "--root", str(repo)]) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1
    assert "check:python/tests" in lines[0]
    assert "2" in lines[0] and "J-1" in lines[0] and "J-2" in lines[0]


@pytest.mark.ac("E28-AC-04")
def test_scan_json_has_evidence_and_unclassified(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    retro = _load()
    _summary(
        repo,
        "J-1",
        failed=[("T1", "abc123", ["python/tests"])],
        findings=[{"task": "T1", "id": "F-3", "title": "no rule"}],
        stops=[("review", "T1", "round limit")],
    )
    _summary(
        repo,
        "J-2",
        failed=[("T2", "def456", ["python/tests"])],
        stops=[("review", "T2", "blocker")],
    )
    assert retro.main(["scan", "--json", "--root", str(repo)]) == 0
    data = json.loads(capsys.readouterr().out)
    by_kind = {p["kind"]: p for p in data["patterns"]}
    check = by_kind["check:python/tests"]
    assert check["jobs"] == ["J-1", "J-2"]
    assert {(e["job"], e["task"], e["detail"]) for e in check["evidence"]} == {
        ("J-1", "T1", "abc123"),
        ("J-2", "T2", "def456"),
    }
    stop = by_kind["stop:review"]
    assert {e["detail"] for e in stop["evidence"]} == {"round limit", "blocker"}
    assert [(u["job"], u["task"], u["id"]) for u in data["unclassified"]] == [("J-1", "T1", "F-3")]
    assert not any(p["kind"].startswith("rule:") for p in data["patterns"])


@pytest.mark.ac("E28-AC-04")
def test_scan_exits_zero_with_no_patterns(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    retro = _load()
    assert retro.main(["scan", "--root", str(repo)]) == 0
    assert retro.main(["scan", "--json", "--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert '"patterns": []' in out


@pytest.mark.ac("E28-AC-05")
def test_a_kind_named_by_a_spec_is_proposed(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    retro = _load()
    for job, task in (("J-1", "T1"), ("J-2", "T2")):
        _summary(repo, job, failed=[(task, "c", ["python/tests"])], stops=[("gate", task, "r")])
    (repo / "docs" / "specs" / "E50-retro-tests.md").write_text(
        "# E50\n\nRetro pattern: `check:python/tests`\n", encoding="utf-8"
    )
    report = retro.scan(repo)
    kinds = _kinds(report)
    assert kinds["check:python/tests"].proposed is True
    assert kinds["stop:gate"].proposed is False
    assert retro.main(["scan", "--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "check:python/tests" not in out and "stop:gate" in out
    assert retro.main(["scan", "--all", "--root", str(repo)]) == 0
    assert "check:python/tests" in capsys.readouterr().out


@pytest.mark.ac("E28-AC-08")
def test_min_jobs_is_read_from_config(repo: Path) -> None:
    retro = _load()
    (repo / ".agentic" / "config.toml").write_text("[retro]\nmin_jobs = 3\n", encoding="utf-8")
    assert retro.load_settings(repo).min_jobs == 3
    _summary(repo, "J-1", failed=[("T1", "a", ["python/tests"])])
    _summary(repo, "J-2", failed=[("T2", "b", ["python/tests"])])
    assert retro.scan(repo).patterns == []
    _summary(repo, "J-3", failed=[("T3", "c", ["python/tests"])])
    assert list(_kinds(retro.scan(repo))) == ["check:python/tests"]


@pytest.mark.ac("E28-AC-08")
def test_min_jobs_defaults_to_two(repo: Path) -> None:
    assert _load().load_settings(repo).min_jobs == 2


@pytest.mark.ac("E28-AC-08")
@pytest.mark.parametrize("value", ["1", "0", "-3", "2.5", '"2"', "true"])
def test_a_bad_min_jobs_exits_two(
    repo: Path, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    retro = _load()
    (repo / ".agentic" / "config.toml").write_text(
        f"[retro]\nmin_jobs = {value}\n", encoding="utf-8"
    )
    assert retro.main(["scan", "--root", str(repo)]) == 2
    assert "retro.min_jobs" in capsys.readouterr().err


@pytest.mark.ac("E28-AC-11")
def test_retro_uses_only_the_standard_library() -> None:
    tree = ast.parse(RETRO.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    assert names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


@pytest.mark.ac("E28-AC-11")
def test_kit_copy_matches() -> None:
    source = ROOT / ".factory" / "workflow" / "retro.py"
    assert source.read_bytes() == RETRO.read_bytes()
