"""Axis 17: FROST-Mode Selector."""

from __future__ import annotations

from typing import Any


class FrostModeAxis:
    """Bridge reasoning tier to FROST depth and TruthCore execution mode."""

    axis_number = 17
    axis_name = "FROST-Mode Selector"
    description = "Maps tier to FROST layer depth and TruthCore mode"

    MODE_BY_TIER = {
        "trivial": {"frost_layer_depth": 2, "truth_engine_mode": "direct"},
        "moderate": {"frost_layer_depth": 4, "truth_engine_mode": "standard"},
        "high_stakes": {
            "frost_layer_depth": 7,
            "truth_engine_mode": "regulatory_strict",
        },
        "extreme": {"frost_layer_depth": 10, "truth_engine_mode": "full_refinement"},
        "autonomous": {
            "frost_layer_depth": 10,
            "truth_engine_mode": "governed_agentic",
        },
    }

    def resolve_context(self, axis_data: Any) -> dict[str, Any]:
        raw_tier: Any
        if isinstance(axis_data, dict):
            if axis_data.get("tier") is not None:
                raw_tier = axis_data.get("tier")
            else:
                raw_tier = axis_data.get("risk_tier")
        else:
            raw_tier = axis_data

        normalized = raw_tier.strip().lower() if isinstance(raw_tier, str) else ""
        if normalized in self.MODE_BY_TIER:
            tier = normalized
            unrecognized_tier = False
            confidence = 0.9
        else:
            tier = "high_stakes"
            unrecognized_tier = True
            confidence = 0.0

        mode = self.MODE_BY_TIER[tier]
        return {
            "axis": self.axis_number,
            "name": self.axis_name,
            "tier": tier,
            **mode,
            "unrecognized_tier": unrecognized_tier,
            "requires_human_review": unrecognized_tier or tier == "autonomous",
            "confidence": confidence,
        }

    def navigate(self, **kwargs: Any) -> dict[str, Any]:
        return self.resolve_context(kwargs)
