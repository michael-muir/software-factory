"""#110: pre-push gates the commits being pushed, not the working tree; a session's cost is
kept as the exact decimal its JSON holds."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

import pipeline
from tests._ac import REPO_ROOT
from tests._hooks import HookRepo, git, git_ok, output, remote_has_main

sys.path.insert(0, str(REPO_ROOT / "kit" / ".factory" / "gates" / "hooks"))
import run_hook


def test_uncommitted_breakage_does_not_block_a_push_of_good_commits(tmp_path: Path) -> None:
    hr = HookRepo(tmp_path)
    remote = hr.bare_remote(tmp_path)
    (hr.repo / "bad-tests.txt").write_text("x\n", encoding="utf-8")  # untracked, never pushed
    result = hr.push()
    assert result.returncode == 0, output(result)
    assert remote_has_main(remote, hr.env)
    assert (hr.repo / "bad-tests.txt").exists()
    assert "tree" not in git_ok(hr.repo, hr.env, "worktree", "list")


def test_an_uncommitted_fix_does_not_let_a_broken_commit_through(tmp_path: Path) -> None:
    hr = HookRepo(tmp_path)
    remote = hr.bare_remote(tmp_path)
    (hr.repo / "bad-tests.txt").write_text("x\n", encoding="utf-8")
    git_ok(hr.repo, hr.env, "add", "-A")
    assert git(hr.repo, hr.env, "commit", "-q", "-m", "tests fail").returncode == 0
    os.remove(hr.repo / "bad-tests.txt")  # fixed only in the working tree
    result = hr.push()
    assert result.returncode != 0, output(result)
    assert not remote_has_main(remote, hr.env)


def test_pushed_shas_skips_deletions_and_repeats() -> None:
    a, b, zero = "a" * 40, "b" * 40, "0" * 40
    stdin = f"refs/heads/x {a} refs/heads/x {b}\nrefs/heads/y {a} refs/heads/y {zero}\n"
    stdin += f"(delete) {zero} refs/heads/z {b}\n"
    assert run_hook.pushed_shas(stdin) == [a]


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        ("0.44919659999999995", "0.44919659999999995"),
        ("0.12345678901234567890123", "0.12345678901234567890123"),
        ("1.10", "1.1"),
        ("1e1", "10"),
        ("3", "3"),
    ],
)
def test_cost_is_the_exact_decimal_in_the_json(tmp_path: Path, raw: str, stored: str) -> None:
    log = tmp_path / "session.log"
    log.write_text(f'noise\n{{"type": "result", "total_cost_usd": {raw}}}\n', encoding="utf-8")
    assert pipeline._cost(log) == stored


@pytest.mark.parametrize("raw", ["-1", "true", '"0.5"', "NaN"])
def test_a_cost_that_is_not_a_non_negative_number_is_none(tmp_path: Path, raw: str) -> None:
    log = tmp_path / "session.log"
    log.write_text(f'{{"total_cost_usd": {raw}}}\n', encoding="utf-8")
    assert pipeline._cost(log) is None
