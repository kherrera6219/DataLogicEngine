"""Stop production signing when the built installer's provider evidence is incomplete."""

from __future__ import annotations

import json

from backend.evaluation.contracts import (
    ROOT,
    load_provider_model_matrix,
    provider_matrix_findings,
)


def main() -> int:
    try:
        findings = provider_matrix_findings(load_provider_model_matrix())
    except (OSError, ValueError, TypeError) as exc:
        findings = [f"Unreadable quality matrix ({type(exc).__name__})"]
    report = ROOT / "reports" / "provider_evidence_release.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    payload = {"provider_evidence_passed": not findings, "findings": findings}
    report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload))
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
