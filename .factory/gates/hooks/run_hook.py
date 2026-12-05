"""Software Factory git hook launcher (E07, ADR 0012). Standard library only.

The sh hooks in this folder find a Python 3.11+ and run:  run_hook.py <pre-commit|pre-push>

It reads the gate's own settings from .agentic/config.toml, then runs the gate inside the
project's environment (gates.python_command), from the repo root:

    pre-commit:  <python_command> .factory/gates/gate.py --checks <gates.commit_checks>
    pre-push:    <python_command> .factory/gates/gate.py

pre-push gates the commits being pushed (#110). When the tip being pushed is HEAD and the working
tree is clean, the gate runs in place; otherwise it runs in a temporary detached worktree of that
commit, so uncommitted edits can neither fail nor pass the push.

Any non-zero gate exit blocks the commit or push. Bypass once with --no-verify.

The gate runs without git's repository-local variables (E07 AC-18, #125): git sets GIT_DIR for a
hook in a linked worktree, and a gate that inherited it would send every git call in it, a test's
temp repo included, to the repo being pushed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.dont_write_bytecode = True  # a __pycache__ would make the tree look dirty (#110)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gate  # noqa: E402  # the installed gate, one folder up

GATE_RELPATH = ".factory/gates/gate.py"
HOOKS = ("pre-commit", "pre-push")

# What `git rev-parse --local-env-vars` lists (git 2.47); the launcher also asks git itself.
LOCAL_ENV_VARS = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_GRAFT_FILE",
        "GIT_INDEX_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_REPLACE_REF_BASE",
        "GIT_PREFIX",
        "GIT_SHALLOW_FILE",
        "GIT_COMMON_DIR",
    }
)
_CONFIG_PAIR = re.compile(r"GIT_CONFIG_(KEY|VALUE)_\d+")


def _git_local_env_vars() -> frozenset[str]:
    """The names this git calls repository-local, or none when git can't say."""
    try:
        listed = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except OSError:
        return frozenset()
    return frozenset(listed.stdout.split()) if listed.returncode == 0 else frozenset()


def gate_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment the gate runs with: `environ` without git's repository-local variables."""
    drop = LOCAL_ENV_VARS | _git_local_env_vars()
    return {
        name: value
        for name, value in environ.items()
        if name not in drop and not _CONFIG_PAIR.fullmatch(name)
    }


def gate_args(hook: str, settings: gate.Settings) -> list[str]:
    """The gate arguments each hook runs (E07 AC-05, AC-06)."""
    if hook == "pre-commit":
        return [GATE_RELPATH, "--checks", ",".join(settings.commit_checks)]
    return [GATE_RELPATH]


ZERO_SHA = re.compile(r"0+")


def pushed_shas(lines: str) -> list[str]:
    """The distinct commits a pre-push hook's stdin names, deletions left out, in order."""
    shas: list[str] = []
    for line in lines.splitlines():
        parts = line.split()
        if len(parts) == 4 and not ZERO_SHA.fullmatch(parts[1]) and parts[1] not in shas:
            shas.append(parts[1])
    return shas


def _git_out(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        env=gate_env(os.environ),
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def runs_in_place(root: Path, sha: str) -> bool:
    """True when `sha` is HEAD and nothing, untracked files included, differs from it."""
    head = _git_out(root, "rev-parse", "HEAD")
    if not head or head != _git_out(root, "rev-parse", f"{sha}^{{commit}}"):
        return False
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        env=gate_env(os.environ),
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    changed = [
        line
        for line in status.stdout.splitlines()
        if line.strip() and "__pycache__/" not in line.replace("\\", "/")
    ]
    return status.returncode == 0 and not changed


def _gate_at(root: Path, sha: str, command: list[str]) -> int:
    """Run the gate on commit `sha` in a temporary detached worktree, then remove it."""
    holder = Path(tempfile.mkdtemp(prefix="factory-pre-push-"))
    tree = holder / "tree"
    try:
        added = subprocess.run(
            ["git", "worktree", "add", "-q", "--detach", str(tree), sha],
            cwd=root,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        if added.returncode != 0:
            print(f"factory hook: could not check out {sha[:12]} to gate it", file=sys.stderr)
            return 1
        print(f"factory hook: gating pushed commit {sha[:12]} in a clean worktree", flush=True)
        return subprocess.run(command, cwd=tree, env=gate_env(os.environ)).returncode
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(tree)],
            cwd=root,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        shutil.rmtree(holder, ignore_errors=True)
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=root,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
        )


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in HOOKS:
        print(f"usage: run_hook.py {{{'|'.join(HOOKS)}}}", file=sys.stderr)
        return 2
    hook = args[0]
    try:
        root = gate.find_root(Path.cwd())
        settings = gate.Settings.load(root)
    except gate.GateError as exc:
        print(f"factory hook: gate: {exc}", file=sys.stderr)
        return 1
    command = list(settings.python_command)
    found = shutil.which(command[0])
    if found is None:
        print(
            f"factory hook: {command[0]} not found on PATH (gates.python_command)",
            file=sys.stderr,
        )
        return 1
    if os.sep in found or (os.altsep and os.altsep in found):
        found = os.path.abspath(found)  # a relative python_command must survive a cwd change
    full = [found, *command[1:], *gate_args(hook, settings)]
    if hook == "pre-push":
        shas = [] if sys.stdin is None or sys.stdin.isatty() else pushed_shas(sys.stdin.read())
        away = [sha for sha in shas if not runs_in_place(root, sha)]
        for sha in away:
            if _gate_at(root, sha, full) != 0:
                return 1
        if away and len(away) == len(shas):
            return 0
    if hook == "pre-commit":
        print("factory hook: checking the working tree, unstaged changes included", flush=True)
    completed = subprocess.run(full, cwd=root, env=gate_env(os.environ))
    return 0 if completed.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
