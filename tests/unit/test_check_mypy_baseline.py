import subprocess
from collections import Counter

import pytest

from scripts.dev import check_mypy_baseline as gate


def _completed(returncode: int, stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=""
    )


def test_run_mypy_counts_errors_per_file_and_normalizes_windows_paths(monkeypatch):
    stdout = (
        "backend\\a.py:3: error: Bad  [attr-defined]\n"
        "backend/a.py:9:5: error: Bad  [arg-type]\n"
        "backend/a.py:9: note: See docs\n"
        "sdk/b.py:1: error: Bad  [misc]\n"
    )
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: _completed(1, stdout))

    counts, _ = gate.run_mypy()

    assert counts == Counter({"backend/a.py": 2, "sdk/b.py": 1})


@pytest.mark.parametrize(
    "returncode,stdout", [(2, "mypy: error: bad config\n"), (1, "")]
)
def test_run_mypy_refuses_to_treat_a_crash_as_a_count(monkeypatch, returncode, stdout):
    monkeypatch.setattr(
        gate.subprocess, "run", lambda *a, **k: _completed(returncode, stdout)
    )

    with pytest.raises(gate.MypyRunError):
        gate.run_mypy()


def test_compare_flags_increases_new_files_and_decreases():
    baseline = {"a.py": 2, "b.py": 3, "gone.py": 1}
    actual = Counter({"a.py": 3, "b.py": 1, "new.py": 1})

    regressions, improvements = gate.compare(baseline, actual)

    assert regressions == [
        "a.py: 3 errors (baseline 2)",
        "new.py: 1 errors (baseline 0)",
    ]
    assert improvements == [
        "b.py: 1 errors (baseline 3)",
        "gone.py: 0 errors (baseline 1)",
    ]


def test_main_fails_on_regression_and_on_stale_baseline(monkeypatch):
    monkeypatch.setattr(gate, "load_baseline", lambda: {"a.py": 1})

    monkeypatch.setattr(gate, "run_mypy", lambda: (Counter({"a.py": 2}), ""))
    assert gate.main([]) == 1

    monkeypatch.setattr(gate, "run_mypy", lambda: (Counter(), ""))
    assert gate.main([]) == 1

    monkeypatch.setattr(gate, "run_mypy", lambda: (Counter({"a.py": 1}), ""))
    assert gate.main([]) == 0
