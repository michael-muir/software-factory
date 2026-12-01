"""Software Factory git hook launcher (E07, ADR 0012). Standard library only.

The sh hooks in this folder find a Python 3.11+ and run:  run_hook.py <pre-commit|pre-push>

It reads the gate's own settings from .agentic/config.toml, then runs the gate inside the
project's environment (gates.python_command), from the repo root:

    pre-commit:  <python_command> .factory/gates/gate.py --checks <gates.commit_checks>
    pre-push:    <python_command> .factory/gates/gate.py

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
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gate  # the installed gate, one folder up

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
    if hook == "pre-commit":
        print("factory hook: checking the working tree, unstaged changes included", flush=True)
    completed = subprocess.run(
        [found, *command[1:], *gate_args(hook, settings)], cwd=root, env=gate_env(os.environ)
    )
    return 0 if completed.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
