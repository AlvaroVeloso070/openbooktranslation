"""`live` tests are skipped unless OBT_LIVE_TESTS=1."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

CONFTEST = Path(__file__).parent / "conftest.py"

DUMMY_LIVE_TEST = """
import pytest

@pytest.mark.live
def test_dummy_live():
    pass

def test_dummy_offline():
    pass
"""


@pytest.mark.live
def test_live_dummy_is_only_run_when_enabled() -> None:
    # If this body runs at all, live tests must have been enabled explicitly.
    assert os.environ.get("OBT_LIVE_TESTS") == "1"


@pytest.fixture
def live_suite(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    # The copied conftest imports test helpers (``tests.helpers.keychain``).
    monkeypatch.setenv("PYTHONPATH", str(CONFTEST.parent.parent))
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makeini(
        "[pytest]\nmarkers =\n    live: real engine\n    epubcheck: epubcheck\n    slow: slow\n"
    )
    pytester.makepyfile(test_dummy=DUMMY_LIVE_TEST)
    return pytester


def test_live_test_is_skipped_without_env(
    live_suite: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OBT_LIVE_TESTS", raising=False)

    result = live_suite.runpytest_subprocess("-p", "no:cacheprovider", "-rs")

    result.assert_outcomes(passed=1, skipped=1)
    result.stdout.fnmatch_lines(["*OBT_LIVE_TESTS=1*"])


def test_live_test_is_skipped_when_env_is_not_1(
    live_suite: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OBT_LIVE_TESTS", "0")

    result = live_suite.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=1, skipped=1)


def test_live_test_runs_with_env(
    live_suite: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OBT_LIVE_TESTS", "1")

    result = live_suite.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=2)
