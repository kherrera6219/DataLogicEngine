"""Legacy non-probabilistic governance score calculator.

Computes a weighted, non-probabilistic ``governance_score`` in ``[0.0, 1.0]``
for legacy and benchmark callers only. The score is NOT a probability that an
answer is correct. The live production path is
``backend/governed_execution/quality.py::calculate_governance_score()``
(formula identifier ``dle-confidence.v1``).

Four weighted dimensions:

  G = w_e * evidence_quality
    + w_k * ka_consensus
    + w_p * persona_agreement
    + w_g * gate_factor

Weights (sum to 1.0):
  w_e = 0.35  evidence quality  — completeness and corroboration of evidence
  w_k = 0.30  KA consensus      — agreement across knowledge algorithms
  w_p = 0.20  persona agreement — cross-persona synthesis alignment
  w_g = 0.15  gate factor       — TruthGate security/regulatory outcome

A numeric score is returned only when all four components are measured. Missing
inputs or unknown gate decisions yield ``status="not_measured"`` and
``governance_score=None``. Attribute, lazy-load, or calculation failures raise
:class:`GovernanceScoreCalculationError`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

logger = logging.getLogger(__name__)

_W_EVIDENCE = 0.35
_W_KA = 0.30
_W_PERSONA = 0.20
_W_GATE = 0.15

_GATE_SCORES: dict[str, float] = {
    "allow": 1.0,
    "escalate": 0.6,
    "hitl": 0.4,
    "block": 0.0,
}


class GovernanceScoreCalculationError(RuntimeError):
    """Raised when governance score inputs fail to load or compute."""


@dataclass(frozen=True)
class GovernanceScoreResult:
    """Structured result for legacy non-probabilistic governance scoring."""

    status: Literal["measured", "not_measured"]
    governance_score: float | None
    missing_components: tuple[str, ...]
    components: dict[str, float | None]


class GovernanceScoreCalculator:
    """Compute a non-probabilistic governance score for legacy/benchmark callers."""

    def evaluate(
        self,
        run: Any,
        ka_results: list[dict[str, Any]] | None = None,
        gate_decision: str | None = None,
    ) -> GovernanceScoreResult:
        """Evaluate all four governance score components for a run.

        Parameters
        ----------
        run : TraceRun
            Completed TraceRun with linked evidence_items, personas, ka_invocations.
        ka_results : list, optional
            Raw KA result dicts (from SDK trace). Used when TraceRun relationships
            are not yet loaded.
        gate_decision : str, optional
            TruthGate outcome: 'allow' | 'block' | 'escalate' | 'hitl'.
            Falls back to ``run.truthgate_decision`` if omitted.

        Returns
        -------
        GovernanceScoreResult
            ``status="measured"`` with ``governance_score`` in ``[0.0, 1.0]`` when
            all four components are measured, or ``status="not_measured"`` with
            ``governance_score=None`` and ``missing_components`` populated.

        Raises
        ------
        GovernanceScoreCalculationError
            When loading inputs or computing any component raises an error.
        """
        try:
            evidence_score = self._evidence_quality(run)
            ka_score = self._ka_consensus(run, ka_results)
            persona_score = self._persona_agreement(run)
            raw_gate = (
                gate_decision
                if gate_decision is not None
                else getattr(run, "truthgate_decision", None)
            )
            gate_score = self._gate_factor(raw_gate)
        except GovernanceScoreCalculationError:
            raise
        except Exception as exc:
            raise GovernanceScoreCalculationError(
                "Governance score evaluation failed"
            ) from exc

        components: dict[str, float | None] = {
            "evidence_quality": evidence_score,
            "ka_consensus": ka_score,
            "persona_agreement": persona_score,
            "gate_factor": gate_score,
        }
        if (
            evidence_score is None
            or ka_score is None
            or persona_score is None
            or gate_score is None
        ):
            missing_components = tuple(
                name for name, value in components.items() if value is None
            )
            logger.debug(
                "governance_score not_measured: missing=%s components=%s",
                missing_components,
                components,
            )
            return GovernanceScoreResult(
                status="not_measured",
                governance_score=None,
                missing_components=missing_components,
                components=components,
            )

        weighted = (
            _W_EVIDENCE * evidence_score
            + _W_KA * ka_score
            + _W_PERSONA * persona_score
            + _W_GATE * gate_score
        )
        result = max(0.0, min(1.0, weighted))
        logger.debug(
            "governance_score measured: evidence=%.3f ka=%.3f persona=%.3f gate=%.3f -> %.3f",
            evidence_score,
            ka_score,
            persona_score,
            gate_score,
            result,
        )
        return GovernanceScoreResult(
            status="measured",
            governance_score=result,
            missing_components=(),
            components=components,
        )

    def calculate(
        self,
        run: Any,
        ka_results: list[dict[str, Any]] | None = None,
        gate_decision: str | None = None,
    ) -> float | None:
        """Return the weighted governance score in ``[0.0, 1.0]``, or ``None``.

        Thin wrapper around :meth:`evaluate` returning ``result.governance_score``.
        """
        return self.evaluate(
            run, ka_results=ka_results, gate_decision=gate_decision
        ).governance_score

    @staticmethod
    def _evidence_quality(run: Any) -> float | None:
        """Score based on evidence count and pass/fail corroboration."""
        try:
            raw_items = run.evidence_items
            items = list(raw_items) if raw_items else []
        except Exception as exc:
            raise GovernanceScoreCalculationError(
                "Failed to load evidence_items"
            ) from exc

        if not items:
            return None

        total = len(items)
        passed = sum(
            1
            for e in items
            if getattr(e, "status", "pass") in ("pass", "corroborated", "verified")
        )
        # Completeness bonus — more evidence = more trustworthy up to a cap
        completeness = min(1.0, total / 10.0)
        corroboration = passed / total
        return 0.6 * corroboration + 0.4 * completeness

    @staticmethod
    def _ka_consensus(
        run: Any, ka_results: list[dict[str, Any]] | None
    ) -> float | None:
        """Agreement across KA invocations — fraction that passed."""
        try:
            raw_invocations = run.ka_invocations
            invocations = list(raw_invocations) if raw_invocations else []
        except Exception as exc:
            raise GovernanceScoreCalculationError(
                "Failed to load ka_invocations"
            ) from exc

        if invocations:
            passed = sum(
                1
                for k in invocations
                if getattr(k, "status", "pass") in ("pass", "success")
            )
            return passed / len(invocations)

        if ka_results:
            passed = sum(
                1 for k in ka_results if k.get("status") in ("pass", "success")
            )
            return passed / len(ka_results)

        return None

    @staticmethod
    def _persona_agreement(run: Any) -> float | None:
        """Cross-persona synthesis alignment — fraction of personas that reached consensus."""
        try:
            raw_personas = run.personas
            personas = list(raw_personas) if raw_personas else []
        except Exception as exc:
            raise GovernanceScoreCalculationError("Failed to load personas") from exc

        if not personas:
            return None

        agreed = sum(
            1 for p in personas if getattr(p, "consensus_reached", None) is not False
        )
        return agreed / len(personas)

    @staticmethod
    def _gate_factor(gate_decision: str | None) -> float | None:
        """Map a known TruthGate outcome to a governance score factor, or None."""
        if gate_decision is None:
            return None
        if not isinstance(gate_decision, str):
            raise GovernanceScoreCalculationError(
                f"gate_decision must be str or None, got {type(gate_decision).__name__}"
            )
        key = gate_decision.lower().strip()
        if not key:
            return None
        return _GATE_SCORES.get(key)


ConfidenceCalculator = GovernanceScoreCalculator
