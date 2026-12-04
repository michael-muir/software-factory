"""Software Factory pytest plugin: registers the `ac` mark that ties a test to a spec AC.

Tag a test with `@pytest.mark.ac("E01-AC-01")`; the PR evidence draft binds it to that test
(ADR 0054). The python profile's tests check and mutation's kill test run pytest through this
file, which loads it as a plugin, so the mark is known without a conftest.py in the repo.
Standard library only, apart from pytest itself.

Usage: python .factory/gates/tools/pytest_ac.py [pytest args...]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

MARKER = "ac(id): acceptance criterion from a spec that this test covers"


def pytest_configure(config: Any) -> None:  # Any: pytest.Config, without importing pytest here
    """Register the `ac` mark, so pytest doesn't warn and --strict-markers accepts it."""
    config.addinivalue_line("markers", MARKER)


def main(argv: list[str]) -> int:
    """Run pytest with this plugin, the way `python -m pytest` would from the current folder."""
    here = str(Path(__file__).resolve().parent)
    sys.path[:0] = [os.getcwd(), here]  # `-m pytest` puts the cwd first; -p needs this folder
    import pytest

    return int(pytest.main(["-p", "pytest_ac", *argv]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
