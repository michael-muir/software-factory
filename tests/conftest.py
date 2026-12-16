from __future__ import annotations

import os

import pytest

from tests._ac import COLLECTED_AC_IDS, REPO_ROOT


def pytest_configure(config: pytest.Config) -> None:
    """Drop coverage data left by earlier runs, before any xdist worker starts.

    With pytest-xdist, coverage runs in parallel mode, and `coverage report` combines every
    `.coverage*` file it finds. Stale data would silently raise the reported coverage.
    The controller's own data is still in memory and is written when it exits.
    """
    if os.environ.get("PYTEST_XDIST_WORKER") or "COVERAGE_RUN" not in os.environ:
        return
    for stale in [REPO_ROOT / ".coverage", *REPO_ROOT.glob(".coverage.*")]:
        if stale.is_file():
            stale.unlink()


# Driven-run pipeline tests: each drives a whole job through real git repos and takes 20-100 s.
# Marked slow here, not in the (locked) files, so mutation's `-m "not slow"` kill test stays fast;
# the gate's tests check and CI still run them.
DRIVEN_RUN_MODULES = frozenset(
    {
        "test_pipeline_adversary_tests.py",
        "test_pipeline_checkpoints.py",
        "test_pipeline_gate_review.py",
        "test_pipeline_red_verifier.py",
        "test_pipeline_relock.py",
        "test_pipeline_review_regate.py",
        "test_pipeline_review_resume_red.py",
        "test_pipeline_reviewer_handoffs.py",
        "test_pipeline_run.py",
        "test_pipeline_ship.py",
        "test_retro_summary.py",
        "test_retro_nudge.py",
    }
)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    ids: set[str] = set()
    for item in items:
        if item.path.name in DRIVEN_RUN_MODULES:
            item.add_marker(pytest.mark.slow)
        for marker in item.iter_markers(name="ac"):
            ids.update(str(arg) for arg in marker.args)
    config.stash[COLLECTED_AC_IDS] = ids


MAX_AUTO_WORKERS = 8  # #108: on a many-core machine, `-n auto` starved the timing tests


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int:
    """`-n auto` uses at most 8 workers; PYTEST_XDIST_AUTO_NUM_WORKERS still overrides it."""
    return max(1, min(os.cpu_count() or 1, MAX_AUTO_WORKERS))
