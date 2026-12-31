"""PR90 TST-02: offline recording supports native paths and local file URIs."""

import json
import sys
from types import SimpleNamespace

import pytest

from backend.dmrf.mlflow_tracker import DMRFMLflowTracker
from backend.truth_engine.truth_memory.mlflow_tracker import TruthMemoryMLflowTracker


@pytest.mark.parametrize("file_uri", [False, True])
@pytest.mark.parametrize("kind", ["dmrf", "truthmemory"])
def test_unavailable_mlflow_writes_to_the_configured_directory(
    tmp_path, monkeypatch, file_uri, kind
):
    directory = tmp_path / "local runs %23 #1"
    monkeypatch.setenv(
        "MLFLOW_TRACKING_URI", directory.as_uri() if file_uri else str(directory)
    )
    monkeypatch.setitem(sys.modules, "mlflow", None)
    if kind == "dmrf":
        result = DMRFMLflowTracker().record(
            SimpleNamespace(
                run_id="fixture", tier="moderate", ok=True, steps=[], axis_vector=None
            )
        )
        target = directory / "dmrf_runs.jsonl"
        identifier = "run_id"
    else:
        result = TruthMemoryMLflowTracker().record_session({"session_id": "fixture"})
        target = directory / "truthmemory_sessions.jsonl"
        identifier = "session_id"

    assert result == {"tracked": True, "backend": "jsonl", "path": str(target)}
    assert json.loads(target.read_text(encoding="utf-8"))[identifier] == "fixture"
