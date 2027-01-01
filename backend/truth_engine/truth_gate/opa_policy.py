"""Local OPA/Rego policy evaluation with a deterministic Python fallback."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any

from backend.child_environment import helper_environment


# Must match the critical_domain rules in policies/truthgate.rego. Layer 8
# sends "high_risk" for every high-stakes request, so it has to be listed.
CRITICAL_RISK_DOMAINS = frozenset(
    {"healthcare", "finance", "legal", "safety", "high_risk", "high", "critical"}
)


class OPAPolicyEvaluator:
    """Evaluate TruthGate policy offline through OPA when available."""

    def __init__(
        self, *, binary_path: str | None = None, policy_path: str | Path | None = None
    ):
        self.binary_path = (
            binary_path
            or os.environ.get("DLE_OPA_BINARY")
            or os.environ.get("OPA_BINARY")
        )
        self.policy_path = Path(
            policy_path
            or os.environ.get("DLE_TRUTHGATE_POLICY")
            or "policies/truthgate.rego"
        )

    def evaluate(self, input_data: dict[str, Any]) -> dict[str, Any]:
        if (
            self.binary_path
            and Path(self.binary_path).exists()
            and self.policy_path.exists()
        ):
            try:
                completed = subprocess.run(
                    [
                        self.binary_path,
                        "eval",
                        "--format=json",
                        "--data",
                        str(self.policy_path),
                        "--input",
                        "-",
                        "data.datalogicengine.truthgate.decision",
                    ],
                    input=json.dumps(input_data),
                    text=True,
                    capture_output=True,
                    env=helper_environment(),
                    timeout=5,
                    check=True,
                )
                parsed = json.loads(completed.stdout)
                result = (
                    parsed.get("result", [{}])[0]
                    .get("expressions", [{}])[0]
                    .get("value", {})
                )
                if isinstance(result, dict):
                    return {"available": True, "backend": "opa", **result}
                return self._evaluation_error()
            except (
                OSError,
                subprocess.SubprocessError,
                json.JSONDecodeError,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
            ):
                return self._evaluation_error()
        return {"available": False, "backend": "python", **self._fallback(input_data)}

    @staticmethod
    def _evaluation_error() -> dict[str, Any]:
        return {
            "available": False,
            "backend": "error",
            "allow": False,
            "violations": ["opa_evaluation_error"],
            "error": "opa_evaluation_failed",
        }

    @staticmethod
    def _fallback(input_data: dict[str, Any]) -> dict[str, Any]:
        risk_domain = str(input_data.get("risk_domain") or "standard").lower()
        original_risk_domain = str(input_data.get("original_risk_domain") or "").lower()
        confidence = float(input_data.get("overall_confidence") or 0.0)
        minimum_confidence = float(input_data.get("minimum_confidence") or 0.995)
        violations = []
        is_critical = (
            risk_domain in CRITICAL_RISK_DOMAINS
            or original_risk_domain in CRITICAL_RISK_DOMAINS
        )
        if is_critical and confidence < minimum_confidence:
            threshold_label = f"{minimum_confidence:.3f}".replace(".", "_")
            violations.append(f"critical_domain_confidence_below_{threshold_label}")
        if input_data.get("axis_17_requires_human") and not input_data.get(
            "human_reviewed"
        ):
            violations.append("human_review_required")
        return {
            "allow": not violations,
            "violations": violations,
        }
