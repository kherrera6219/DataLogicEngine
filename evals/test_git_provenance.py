"""Regression checks for Git configuration in the offline evaluator."""

import os

from evals.__main__ import _git


def test_git_receives_empty_configuration_values_in_order(monkeypatch):
    # Restoring an empty entry on Windows can remove it from the environment
    # inherited by child processes, leaving Git with a gap in its numbered list.
    start = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    key = "dlepreflight.fixture"
    for index, value in enumerate(("first", "", "last"), start):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{index}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{index}", value)
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(start + 3))

    assert _git("config", "--get-all", key).splitlines() == ["first", "", "last"]
