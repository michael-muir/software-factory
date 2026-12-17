"""E28-T3: `retro.py draft`, the role and skill text, and the scan-to-draft loop end to end.

Covers E28 AC-06, AC-09 and AC-10. Expectations come from the E28 spec and design note.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "kit" / ".factory"
RETRO = KIT / "workflow" / "retro.py"
TEMPLATE = KIT / "workflow" / "templates" / "spec.md"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("retro_draft_under_test", RETRO)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["retro_draft_under_test"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    (tmp_path / "docs" / "specs").mkdir(parents=True)
    templates = tmp_path / ".factory" / "workflow" / "templates"
    templates.mkdir(parents=True)
    (templates / "spec.md").write_bytes(TEMPLATE.read_bytes())
    return tmp_path


def _failed(repo: Path, job: str, task: str, commit: str, check: str) -> None:
    work = repo / ".git" / "factory" / "work"
    work.mkdir(parents=True, exist_ok=True)
    text = "\n".join(
        [
            "version = 1",
            f"job = {json.dumps(job)}",
            "",
            "[[gates]]",
            f"task = {json.dumps(task)}",
            f"commit = {json.dumps(commit)}",
            'verdict = "fail"',
            f"failed = [{json.dumps(check)}]",
            "",
        ]
    )
    (work / f"{job}.summary.toml").write_text(text, encoding="utf-8")


def _two_jobs(repo: Path) -> None:
    _failed(repo, "J-1", "E90-T1", "abc1234", "python/tests")
    _failed(repo, "J-2", "E91-T2", "def5678", "python/tests")


@pytest.mark.ac("E28-AC-06")
def test_draft_writes_a_draft_spec_citing_every_occurrence(repo: Path) -> None:
    retro = _load()
    _two_jobs(repo)
    path = retro.draft(repo, "check:python/tests", "E60")
    assert path == repo / "docs" / "specs" / "E60-retro-check-python-tests.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# E60")
    assert "**Draft" in text
    assert "Retro pattern: `check:python/tests`" in text
    for cited in ("J-1", "J-2", "E90-T1", "E91-T2", "abc1234", "def5678"):
        assert cited in text
    assert "## Acceptance criteria" in text


@pytest.mark.ac("E28-AC-06")
def test_draft_cli_writes_the_file(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    retro = _load()
    _two_jobs(repo)
    code = retro.main(["draft", "check:python/tests", "--epic", "E61", "--root", str(repo)])
    assert code == 0
    assert (repo / "docs" / "specs" / "E61-retro-check-python-tests.md").is_file()
    assert "E61-retro-check-python-tests.md" in capsys.readouterr().out


@pytest.mark.ac("E28-AC-06")
def test_draft_refuses_a_kind_that_is_not_a_pattern(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    retro = _load()
    _failed(repo, "J-1", "T1", "a", "python/tests")
    code = retro.main(["draft", "check:python/tests", "--epic", "E62", "--root", str(repo)])
    assert code != 0
    assert "pattern" in capsys.readouterr().err
    assert list((repo / "docs" / "specs").iterdir()) == []


@pytest.mark.ac("E28-AC-06")
def test_draft_refuses_an_epic_that_already_has_a_spec(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    retro = _load()
    _two_jobs(repo)
    existing = repo / "docs" / "specs" / "E63-something-else.md"
    existing.write_text("# E63\n", encoding="utf-8")
    code = retro.main(["draft", "check:python/tests", "--epic", "E63", "--root", str(repo)])
    assert code != 0
    assert "E63" in capsys.readouterr().err
    assert sorted(p.name for p in (repo / "docs" / "specs").iterdir()) == [existing.name]


@pytest.mark.ac("E28-AC-06")
def test_draft_refuses_an_existing_file(repo: Path) -> None:
    retro = _load()
    _two_jobs(repo)
    retro.draft(repo, "check:python/tests", "E64")
    target = repo / "docs" / "specs" / "E64-retro-check-python-tests.md"
    target.write_text("kept\n", encoding="utf-8")
    assert retro.main(["draft", "check:python/tests", "--epic", "E64", "--root", str(repo)]) != 0
    assert target.read_text(encoding="utf-8") == "kept\n"


@pytest.mark.ac("E28-AC-10")
def test_a_repeated_check_becomes_a_draft_and_then_is_proposed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    retro = _load()
    _two_jobs(repo)
    assert retro.main(["scan", "--json", "--root", str(repo)]) == 0
    [pattern] = json.loads(capsys.readouterr().out)["patterns"]
    assert pattern["kind"] == "check:python/tests"
    assert pattern["jobs"] == ["J-1", "J-2"]

    assert retro.main(["draft", "check:python/tests", "--epic", "E70", "--root", str(repo)]) == 0
    capsys.readouterr()
    text = (repo / "docs" / "specs" / "E70-retro-check-python-tests.md").read_text(encoding="utf-8")
    assert "J-1" in text and "J-2" in text

    assert retro.main(["scan", "--root", str(repo)]) == 0
    assert "check:python/tests" not in capsys.readouterr().out
    assert retro.main(["scan", "--all", "--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "check:python/tests" in out and "proposed" in out


ROLE_AND_SKILL = [
    KIT / "agents" / "core" / "retro.md",
    KIT / "skills" / "retro" / "SKILL.md",
]


@pytest.mark.ac("E28-AC-09")
@pytest.mark.parametrize("path", ROLE_AND_SKILL, ids=lambda p: p.name)
def test_role_and_skill_describe_the_retro_loop(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for needed in ("retro.py scan", "retro.py draft", "docs.py check", "retro/<date>", "PR"):
        assert needed in text, needed
    lowered = text.lower()
    assert "gates" in lowered and "standards" in lowered and "templates" in lowered
    assert "never" in lowered or "must not" in lowered or "don't" in lowered


@pytest.mark.ac("E28-AC-09")
@pytest.mark.parametrize("path", ROLE_AND_SKILL, ids=lambda p: p.name)
def test_the_repo_copies_match_the_kit(path: Path) -> None:
    mine = ROOT / path.relative_to(ROOT / "kit")
    assert mine.read_bytes() == path.read_bytes()
