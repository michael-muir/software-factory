"""Software Factory pytest hooks: registers the `ac` mark that ties a test to a spec AC (ADR 0054).

Tag a test with `@pytest.mark.ac("E01-AC-01")`; the PR evidence draft binds it to that test.
"""

from __future__ import annotations

from typing import Any


def pytest_configure(config: Any) -> None:
    config.addinivalue_line(
        "markers", "ac(id): acceptance criterion from a spec that this test covers"
    )
