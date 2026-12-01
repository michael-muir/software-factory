"""Where git is, for tests that narrow PATH to git alone.

Under Git for Windows' own `sh` (which runs every git hook), `git` resolves to
`<Git>/mingw64/bin/git.exe`, a folder full of MinGW DLLs. A PATH narrowed to that folder can make
other Windows programs started with it crash (0xC0000005), so on Windows these tests use
`<Git>/cmd`, which holds git.exe and nothing else, and keep the rest of the Git install off PATH.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def git_install_root(git: Path) -> Path | None:
    """The Git for Windows install that holds `git`, or None elsewhere."""
    if os.name != "nt":
        return None
    for parent in git.parents:
        if (parent / "cmd" / "git.exe").is_file() and (parent / "mingw64").is_dir():
            return parent
    return None


def git_dir() -> Path | None:
    """The folder to put on PATH for git: `<Git>/cmd` on Git for Windows, else git's own."""
    found = shutil.which("git")
    if found is None:
        return None
    git = Path(found).resolve()
    root = git_install_root(git)
    return root / "cmd" if root is not None else git.parent


def inside_git_install(entry: str) -> bool:
    """Whether a PATH entry lies inside the Git for Windows install (cmd/ included)."""
    found = shutil.which("git")
    if found is None or not entry:
        return False
    root = git_install_root(Path(found).resolve())
    if root is None:
        return False
    try:
        Path(entry).resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True
