"""
TruthMemory Metrics Tracker

MLflow-style metrics tracking for performance monitoring.
"""

import logging
import uuid
from datetime import datetime, timedelta, UTC
from typing import Optional, Dict, Any, List, Mapping, Sequence
from collections import defaultdict

logger = logging.getLogger(__name__)

HALLUCINATION_METHODOLOGY_VERSION = "dle-hallucination.v1"
HALLUCINATION_METHODOLOGY = (
    "Ratio of factual claims verified as 'unsupported' or 'contradicted' to "
    "all evaluated factual claims (excluding non-factual statements). "
    "Claims marked 'insufficient' are tracked separately as unverified/"
    "abstention-eligible and included only in unsupported_or_insufficient_rate. "
    "When total_factual_claims == 0, status is 'not_measured' and "
    "hallucination_rate is None (never silently 0.0)."
)
VALID_CLAIM_STATUSES = frozenset(
    {"supported", "unsupported", "contradicted", "insufficient"}
)
HALLUCINATED_CLAIM_STATUSES = frozenset({"unsupported", "contradicted"})


def _extract_record_claim_statuses(record: Mapping[str, Any]) -> list[str]:
    """Extract factual claim statuses from a record or observed trace payload."""
    source: Mapping[str, Any] = record
    observed = record.get("observed")
    if isinstance(observed, Mapping) and "claims" not in record:
        source = observed

    raw_claims = source.get("claims")
    if isinstance(raw_claims, list):
        statuses: list[str] = []
        for idx, claim in enumerate(raw_claims):
            if not isinstance(claim, Mapping):
                raise ValueError(f"claims[{idx}] must be a mapping")
            is_factual = claim.get("is_factual")
            claim_type = claim.get("claim_type")
            if is_factual is False or (
                claim_type is not None and claim_type != "factual"
            ):
                continue
            status = claim.get("status")
            if not isinstance(status, str) or status not in VALID_CLAIM_STATUSES:
                raise ValueError(f"invalid claim status: {status!r}")
            statuses.append(status)
        return statuses

    raw_outcomes = source.get("claim_outcomes")
    if isinstance(raw_outcomes, list):
        statuses = []
        for status in raw_outcomes:
            if not isinstance(status, str) or status not in VALID_CLAIM_STATUSES:
                raise ValueError(f"invalid claim outcome status: {status!r}")
            statuses.append(status)
        return statuses

    raise ValueError("record must provide 'claims' or 'claim_outcomes' list")


def compute_hallucination_rate(
    records: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Compute the factual-claim hallucination rate with reproducible methodology.

    Returns ``status='not_measured'`` with ``hallucination_rate=None`` when no
    factual claims are present, so unmeasured runs cannot masquerade as 0.0.
    """
    counts = {
        "supported": 0,
        "unsupported": 0,
        "contradicted": 0,
        "insufficient": 0,
    }
    cases_with_hallucination = 0
    evaluated_cases = 0

    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError("each evaluation record must be a mapping")
        statuses = _extract_record_claim_statuses(record)
        evaluated_cases += 1
        case_hallucinated = False
        for status in statuses:
            counts[status] += 1
            if status in HALLUCINATED_CLAIM_STATUSES:
                case_hallucinated = True
        if case_hallucinated:
            cases_with_hallucination += 1

    total_factual = sum(counts.values())
    hallucinated_count = counts["unsupported"] + counts["contradicted"]
    unverified_count = counts["insufficient"]
    non_supported_count = hallucinated_count + unverified_count

    if total_factual == 0:
        return {
            "methodology_version": HALLUCINATION_METHODOLOGY_VERSION,
            "methodology": HALLUCINATION_METHODOLOGY,
            "status": "not_measured",
            "hallucination_rate": None,
            "unsupported_or_insufficient_rate": None,
            "case_hallucination_rate": None,
            "total_factual_claims": 0,
            "supported_claim_count": 0,
            "hallucinated_claim_count": 0,
            "unverified_claim_count": 0,
            "non_supported_claim_count": 0,
            "evaluated_case_count": evaluated_cases,
            "cases_with_hallucination": 0,
            "breakdown": counts,
        }

    return {
        "methodology_version": HALLUCINATION_METHODOLOGY_VERSION,
        "methodology": HALLUCINATION_METHODOLOGY,
        "status": "measured",
        "hallucination_rate": round(hallucinated_count / total_factual, 6),
        "unsupported_or_insufficient_rate": round(
            non_supported_count / total_factual, 6
        ),
        "case_hallucination_rate": (
            round(cases_with_hallucination / evaluated_cases, 6)
            if evaluated_cases > 0
            else None
        ),
        "total_factual_claims": total_factual,
        "supported_claim_count": counts["supported"],
        "hallucinated_claim_count": hallucinated_count,
        "unverified_claim_count": unverified_count,
        "non_supported_claim_count": non_supported_count,
        "evaluated_case_count": evaluated_cases,
        "cases_with_hallucination": cases_with_hallucination,
        "breakdown": counts,
    }


class MetricsTracker:
    """
    Track and aggregate performance metrics.

    Metrics tracked:
    - hallucination_rate
    - simulation_accuracy
    - latency_ms
    - token_spend
    - confidence_score
    - cache_hit_ratio
    """

    METRIC_DEFINITIONS = {
        "hallucination_rate": {
            "unit": "ratio",
            "type": "gauge",
            "lower_is_better": True,
            "methodology_version": HALLUCINATION_METHODOLOGY_VERSION,
            "formula": (
                "hallucinated_claim_count / total_factual_claims "
                "(status in {unsupported, contradicted}; not_measured if 0 claims)"
            ),
        },
        "simulation_accuracy": {
            "unit": "ratio",
            "type": "gauge",
            "lower_is_better": False,
        },
        "latency_ms": {"unit": "ms", "type": "histogram", "lower_is_better": True},
        "token_spend": {"unit": "tokens", "type": "counter", "lower_is_better": True},
        "confidence_score": {
            "unit": "ratio",
            "type": "gauge",
            "lower_is_better": False,
        },
        "cache_hit_ratio": {"unit": "ratio", "type": "gauge", "lower_is_better": False},
        "request_count": {"unit": "count", "type": "counter", "lower_is_better": False},
        "error_count": {"unit": "count", "type": "counter", "lower_is_better": True},
    }

    def __init__(self, db_session=None):
        """Initialize metrics tracker."""
        self.db_session = db_session
        self.in_memory_metrics = defaultdict(list)
        self.aggregates: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"sum": 0, "count": 0, "min": float("inf"), "max": float("-inf")}
        )
        logger.info("MetricsTracker initialized")

    def record(
        self,
        metric_name: str,
        value: float,
        session_id: Optional[str] = None,
        tier: Optional[str] = None,
        llm_model: Optional[str] = None,
        labels: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Record a metric value."""
        metric_id = str(uuid.uuid4())
        timestamp = datetime.now(UTC)

        definition = self.METRIC_DEFINITIONS.get(metric_name, {})

        metric_record = {
            "metric_id": metric_id,
            "session_id": session_id,
            "metric_name": metric_name,
            "metric_value": value,
            "metric_unit": definition.get("unit", ""),
            "metric_type": definition.get("type", "gauge"),
            "tier": tier,
            "llm_model": llm_model,
            "labels": labels or {},
            "timestamp": timestamp.isoformat(),
        }

        agg = self.aggregates[metric_name]
        agg["sum"] += value
        agg["count"] += 1
        agg["min"] = min(agg["min"], value)
        agg["max"] = max(agg["max"], value)

        self.in_memory_metrics[metric_name].append(metric_record)

        if len(self.in_memory_metrics[metric_name]) > 1000:
            self.in_memory_metrics[metric_name] = self.in_memory_metrics[metric_name][
                -500:
            ]

        if self.db_session:
            try:
                from models import TruthMetric

                db_metric = TruthMetric(
                    metric_id=metric_id,
                    session_id=session_id,
                    metric_name=metric_name,
                    metric_value=value,
                    metric_unit=definition.get("unit", ""),
                    metric_type=definition.get("type", "gauge"),
                    tier=tier,
                    llm_model=llm_model,
                    labels=labels,
                    timestamp=timestamp,
                )
                self.db_session.add(db_metric)
                self.db_session.commit()
            except Exception as e:
                logger.error(f"Failed to persist metric: {e}")

        return metric_record

    def get_metric(
        self,
        metric_name: str,
        time_range: Optional[timedelta] = None,
        tier: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Get metric values with optional filters."""
        if not self.db_session:
            metrics = self.in_memory_metrics.get(metric_name, [])
            if tier:
                metrics = [m for m in metrics if m.get("tier") == tier]
            return metrics

        try:
            from models import TruthMetric

            query = self.db_session.query(TruthMetric).filter_by(
                metric_name=metric_name
            )

            if tier:
                query = query.filter_by(tier=tier)

            if time_range:
                cutoff = datetime.now(UTC) - time_range
                query = query.filter(TruthMetric.timestamp >= cutoff)

            return [
                m.to_dict()
                for m in query.order_by(TruthMetric.timestamp.desc()).limit(1000).all()
            ]
        except Exception as e:
            logger.error(f"Failed to get metrics from DB: {e}")
            return []

    def get_aggregate(self, metric_name: str) -> Dict[str, Any]:
        """Get aggregate statistics for a metric."""
        agg = self.aggregates.get(metric_name)

        if not agg or agg["count"] == 0:
            return {
                "metric_name": metric_name,
                "count": 0,
                "avg": 0,
                "min": 0,
                "max": 0,
                "sum": 0,
            }

        return {
            "metric_name": metric_name,
            "count": agg["count"],
            "avg": agg["sum"] / agg["count"],
            "min": agg["min"] if agg["min"] != float("inf") else 0,
            "max": agg["max"] if agg["max"] != float("-inf") else 0,
            "sum": agg["sum"],
        }

    def get_summary(self) -> Dict[str, Any]:
        """Get summary of all tracked metrics."""
        summary: dict[str, Any] = {
            "metrics_tracked": list(self.METRIC_DEFINITIONS.keys()),
            "aggregates": {},
        }

        for metric_name in self.aggregates:
            summary["aggregates"][metric_name] = self.get_aggregate(metric_name)

        return summary

    def get_tier_breakdown(self, metric_name: str) -> Dict[str, Dict[str, float]]:
        """Get metric breakdown by tier."""
        tier_data: defaultdict[str, dict[str, float]] = defaultdict(
            lambda: {"sum": 0, "count": 0}
        )

        for record in self.in_memory_metrics.get(metric_name, []):
            tier = record.get("tier", "unknown")
            tier_data[tier]["sum"] += record["metric_value"]
            tier_data[tier]["count"] += 1

        return {
            tier: {
                "avg": data["sum"] / data["count"] if data["count"] > 0 else 0,
                "count": data["count"],
            }
            for tier, data in tier_data.items()
        }

    def record_request(
        self,
        session_id: str,
        tier: str,
        latency_ms: float,
        tokens: int = 0,
        confidence: float = 0,
        success: bool = True,
    ) -> None:
        """Convenience method to record common request metrics."""
        self.record("request_count", 1, session_id, tier)
        self.record("latency_ms", latency_ms, session_id, tier)

        if tokens > 0:
            self.record("token_spend", tokens, session_id, tier)

        if confidence > 0:
            self.record("confidence_score", confidence, session_id, tier)

        if not success:
            self.record("error_count", 1, session_id, tier)

    def record_hallucination_rate(
        self,
        records: Sequence[Mapping[str, Any]],
        session_id: Optional[str] = None,
        tier: Optional[str] = None,
        llm_model: Optional[str] = None,
        labels: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Compute and, when measured, record hallucination_rate against records."""
        result = compute_hallucination_rate(records)
        if result["status"] == "measured":
            merged_labels = {
                "methodology_version": result["methodology_version"],
                "total_factual_claims": str(result["total_factual_claims"]),
            }
            if labels:
                merged_labels.update(labels)
            self.record(
                "hallucination_rate",
                float(result["hallucination_rate"]),
                session_id=session_id,
                tier=tier,
                llm_model=llm_model,
                labels=merged_labels,
            )
        return result
