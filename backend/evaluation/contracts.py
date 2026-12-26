"""Load and validate the Phase 6 evaluation baseline without provider calls."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = ROOT / "docs" / "evaluation" / "golden_corpus_v1.json"
PROVIDER_MATRIX_PATH = ROOT / "docs" / "evaluation" / "provider_model_matrix_v1.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_golden_corpus() -> dict[str, Any]:
    return _load(CORPUS_PATH)


def load_provider_model_matrix() -> dict[str, Any]:
    from .release import read_document

    return read_document(PROVIDER_MATRIX_PATH.read_bytes())


def detect_provider_model_drift(
    matrix: Mapping[str, Any],
    defaults: Mapping[str, str],
) -> list[str]:
    """Return provider/model manifest mismatches that require re-evaluation."""

    declared: dict[str, set[str]] = {}
    for row in matrix.get("combinations", []):
        if row.get("workflow") == "governed-provider-answer":
            declared.setdefault(str(row["provider"]), set()).add(str(row["model"]))
    return [
        f"{provider}:{','.join(sorted(declared.get(provider, set()))) or 'missing'}->{model}"
        for provider, model in defaults.items()
        if model not in declared.get(provider, set())
    ]


def provider_matrix_findings(matrix: Mapping[str, Any]) -> list[str]:
    """Bind approval to the actual installer and a separately trusted public key."""
    from backend.product_version import PRODUCT_VERSION
    from .release import validate_matrix

    return validate_matrix(
        matrix,
        root=ROOT,
        artifact=ROOT / f"DataLogicEngine Setup {PRODUCT_VERSION}.exe",
        owner_key=os.environ.get("DLE_EVALUATION_OWNER_PUBLIC_KEY", ""),
    )


def provider_matrix_release_ready(matrix: Mapping[str, Any]) -> bool:
    return not provider_matrix_findings(matrix)
