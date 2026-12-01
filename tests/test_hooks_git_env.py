"""E07/T5: the hooks run the gate without git's repository-local variables (E07 AC-18, #125).

Written from the spec, not the implementation. Git gives a hook `GIT_DIR` (and, for a commit,
`GIT_INDEX_FILE`) when it runs in a linked worktree; a gate that inherits them sends every `git`
call in it, a test's temp repo included, to the repo being pushed.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests._ac import REPO_ROOT
from tests._gate import toml_list
from tests._hooks import HookRepo, git, git_ok, output

LAUNCHER = REPO_ROOT / "kit" / ".factory" / "gates" / "hooks" / "run_hook.py"

LOCAL_VARS = subprocess.run(
    ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True
).stdout.split()

# Logs the gate's cwd and every GIT_* variable it was given, then runs the gate.
ENV_WRAPPER = """\
import json, os, subprocess, sys
log = sys.argv[1]
seen = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
with open(log, "a", encoding="utf-8") as out:
    out.write(json.dumps({"cwd": os.getcwd(), "env": seen}) + "\\n")
sys.exit(subprocess.run([sys.executable, *sys.argv[2:]]).returncode)
"""


def _launcher() -> ModuleType:
    sys.path.insert(0, str(LAUNCHER.parent.parent))
    try:
        spec = importlib.util.spec_from_file_location("run_hook_e07_t5", LAUNCHER)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.pop(0)


def _env_repo(tmp_path: Path) -> tuple[HookRepo, Path]:
    hr = HookRepo(tmp_path)
    wrapper = tmp_path / "env_wrapper.py"
    wrapper.write_text(ENV_WRAPPER, encoding="utf-8")
    env_log = tmp_path / "env.log"
    hr.write_gates(f"python_command = {toml_list([sys.executable, str(wrapper), str(env_log)])}")
    git_ok(hr.repo, hr.env, "add", "-A")
    git_ok(hr.repo, hr.env, "commit", "-q", "--no-verify", "-m", "config")
    return hr, env_log


def _runs(env_log: Path) -> list[dict[str, object]]:
    lines = env_log.read_text(encoding="utf-8").splitlines() if env_log.exists() else []
    return [json.loads(line) for line in lines]


# --- the seam -----------------------------------------------------------------------------------


@pytest.mark.ac("E07-AC-18")
def test_gate_env_removes_every_repository_local_variable() -> None:
    environ = {name: "x" for name in LOCAL_VARS}
    environ.update(GIT_CONFIG_KEY_0="user.name", GIT_CONFIG_VALUE_0="someone")
    environ.update(PATH="/bin", HOME="/home/me", GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0")
    got = _launcher().gate_env(environ)
    assert got == {
        "PATH": "/bin",
        "HOME": "/home/me",
        "GIT_EDITOR": "true",
        "GIT_TERMINAL_PROMPT": "0",
    }


@pytest.mark.ac("E07-AC-18")
def test_gate_env_leaves_its_argument_unchanged() -> None:
    environ = {"GIT_DIR": "/repo/.git", "PATH": "/bin"}
    _launcher().gate_env(environ)
    assert environ == {"GIT_DIR": "/repo/.git", "PATH": "/bin"}


# --- real hooks in a linked worktree ------------------------------------------------------------


@pytest.mark.ac("E07-AC-18")
def test_push_from_a_linked_worktree_runs_the_gate_without_git_dir(tmp_path: Path) -> None:
    hr, env_log = _env_repo(tmp_path)
    remote = hr.bare_remote(tmp_path)
    linked = tmp_path / "linked"
    git_ok(hr.repo, hr.env, "worktree", "add", "-q", "-b", "side", str(linked))
    result = git(linked, hr.env, "push", "-q", "origin", "side")
    assert result.returncode == 0, output(result)
    runs = _runs(env_log)
    assert runs, "the gate ran"
    for run in runs:
        env = run["env"]
        assert isinstance(env, dict)
        assert not set(env) & {*LOCAL_VARS, "GIT_CONFIG_KEY_0"}, env
        assert Path(str(run["cwd"])).resolve() == linked.resolve()
    assert git(remote, hr.env, "rev-parse", "--verify", "-q", "refs/heads/side").returncode == 0


@pytest.mark.ac("E07-AC-18")
def test_commit_in_a_linked_worktree_runs_the_gate_without_git_dir_or_index(
    tmp_path: Path,
) -> None:
    hr, env_log = _env_repo(tmp_path)
    linked = tmp_path / "linked"
    git_ok(hr.repo, hr.env, "worktree", "add", "-q", "-b", "side", str(linked))
    (linked / "change.txt").write_text("x\n", encoding="utf-8")
    git_ok(linked, hr.env, "add", "change.txt")
    result = git(linked, hr.env, "commit", "-q", "-m", "change")
    assert result.returncode == 0, output(result)
    runs = _runs(env_log)
    assert runs, "the gate ran"
    for run in runs:
        env = run["env"]
        assert isinstance(env, dict)
        assert not set(env) & set(LOCAL_VARS), env
        assert Path(str(run["cwd"])).resolve() == linked.resolve()


@pytest.mark.ac("E07-AC-18")
def test_push_from_a_linked_worktree_still_blocks_on_a_red_gate(tmp_path: Path) -> None:
    hr, _ = _env_repo(tmp_path)
    remote = hr.bare_remote(tmp_path)
    linked = tmp_path / "linked"
    git_ok(hr.repo, hr.env, "worktree", "add", "-q", "-b", "side", str(linked))
    (linked / "bad-tests.txt").write_text("x\n", encoding="utf-8")
    git_ok(linked, hr.env, "add", "-A")
    git_ok(linked, hr.env, "commit", "-q", "-m", "tests fail")  # tests isn't a commit check
    result = git(linked, hr.env, "push", "-q", "origin", "side")
    assert result.returncode != 0, output(result)
    assert git(remote, hr.env, "rev-parse", "--verify", "-q", "refs/heads/side").returncode != 0
