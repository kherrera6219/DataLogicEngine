"""Canonical governed execution contracts.

These contracts are intentionally transport-neutral. Flask routes, desktop chat,
replay, compatible facades, simulations, and SDK clients all adapt to this
versioned shape instead of owning an execution pipeline.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from hashlib import sha256
import json
import re
from typing import Any

from backend.llm_gateway.completion import ProviderCompletion

GOVERNED_CONTRACT_VERSION = "governed.v1"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def _sha256_json(value: Any) -> str:
    return sha256(_canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class LayerMetadataEnvelope:
    """Typed, immutable view over internal ``_``-prefixed layer handoff keys.

    Preserves backward compatibility with callers that read or write the legacy
    ``request.metadata`` keys while centralizing validation and conversion.
    """

    trace_id: str | None = None
    graph_context_status: str | None = None
    retrieval_decisions: tuple[dict[str, Any], ...] = ()
    knowledge_lifecycle: Mapping[str, Any] = field(default_factory=dict)
    store_chat_history: bool = True
    provider_call_limit: int | None = None
    schema_version: str = "dle.layer-metadata-envelope.v1"

    def __post_init__(self) -> None:
        if self.trace_id is not None and not isinstance(self.trace_id, str):
            raise ValueError("LayerMetadataEnvelope.trace_id must be a string or None")
        if self.graph_context_status is not None and not isinstance(
            self.graph_context_status, str
        ):
            raise ValueError(
                "LayerMetadataEnvelope.graph_context_status must be a string or None"
            )
        if not isinstance(self.store_chat_history, bool):
            raise ValueError("LayerMetadataEnvelope.store_chat_history must be a bool")
        if self.provider_call_limit is not None:
            if (
                isinstance(self.provider_call_limit, bool)
                or not isinstance(self.provider_call_limit, int)
                or self.provider_call_limit < 0
            ):
                raise ValueError(
                    "LayerMetadataEnvelope.provider_call_limit must be a non-negative int or None"
                )
        if not isinstance(self.knowledge_lifecycle, Mapping):
            raise ValueError(
                "LayerMetadataEnvelope.knowledge_lifecycle must be a mapping"
            )
        if isinstance(self.retrieval_decisions, (str, bytes)) or not isinstance(
            self.retrieval_decisions, Sequence
        ):
            raise ValueError(
                "LayerMetadataEnvelope.retrieval_decisions must be a sequence of dicts"
            )
        normalized_decisions: list[dict[str, Any]] = []
        for entry in self.retrieval_decisions:
            if not isinstance(entry, Mapping):
                raise ValueError("Each entry in retrieval_decisions must be a mapping")
            normalized_decisions.append(dict(entry))
        object.__setattr__(self, "retrieval_decisions", tuple(normalized_decisions))
        object.__setattr__(self, "knowledge_lifecycle", dict(self.knowledge_lifecycle))

    @classmethod
    def from_metadata(cls, metadata: Mapping[str, Any]) -> "LayerMetadataEnvelope":
        raw_decisions = metadata.get("_retrieval_decisions")
        decisions = tuple(
            dict(item)
            for item in (
                raw_decisions
                if isinstance(raw_decisions, Sequence)
                and not isinstance(raw_decisions, (str, bytes))
                else ()
            )
            if isinstance(item, Mapping)
        )
        raw_lifecycle = metadata.get("_knowledge_lifecycle")
        lifecycle = dict(raw_lifecycle) if isinstance(raw_lifecycle, Mapping) else {}
        raw_limit = metadata.get("_provider_call_limit")
        if raw_limit is None:
            call_limit: int | None = None
        elif isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
            raise ValueError(
                "request.metadata['_provider_call_limit'] must be an int or None"
            )
        else:
            call_limit = raw_limit
        raw_store = metadata.get("_store_chat_history", True)
        if not isinstance(raw_store, bool):
            raise ValueError("request.metadata['_store_chat_history'] must be a bool")
        raw_trace = metadata.get("_trace_id")
        raw_graph = metadata.get("_graph_context_status")
        return cls(
            trace_id=str(raw_trace) if raw_trace is not None else None,
            graph_context_status=str(raw_graph) if raw_graph is not None else None,
            retrieval_decisions=decisions,
            knowledge_lifecycle=lifecycle,
            store_chat_history=raw_store,
            provider_call_limit=call_limit,
        )

    def to_metadata_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "_store_chat_history": self.store_chat_history,
        }
        if self.trace_id is not None:
            payload["_trace_id"] = self.trace_id
        if self.graph_context_status is not None:
            payload["_graph_context_status"] = self.graph_context_status
        if self.retrieval_decisions:
            payload["_retrieval_decisions"] = [
                dict(item) for item in self.retrieval_decisions
            ]
        if self.knowledge_lifecycle:
            payload["_knowledge_lifecycle"] = dict(self.knowledge_lifecycle)
        if self.provider_call_limit is not None:
            payload["_provider_call_limit"] = self.provider_call_limit
        return payload

    def merge_into(self, metadata: dict[str, Any]) -> None:
        metadata.update(self.to_metadata_dict())


@dataclass(frozen=True, slots=True)
class ReplayManifest:
    """Deterministic SHA-256 manifest binding inputs, KA plan, model, and policy."""

    input_digest: str
    ka_plan_digest: str
    model_provider_digest: str
    policy_version: str
    policy_digest: str
    call_sequence: tuple[str, ...]
    call_sequence_digest: str
    provider: str | None = None
    model: str | None = None
    prompt_digests: tuple[tuple[str, str], ...] = ()
    schema_version: str = "dle.replay-manifest.v1"

    def __post_init__(self) -> None:
        for field_name in (
            "input_digest",
            "ka_plan_digest",
            "model_provider_digest",
            "policy_digest",
            "call_sequence_digest",
        ):
            digest = getattr(self, field_name)
            if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
                raise ValueError(
                    f"ReplayManifest.{field_name} must be a lowercase 64-hex SHA-256 digest"
                )
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("ReplayManifest.policy_version must be non-empty")
        for prompt_id, digest in self.prompt_digests:
            if not isinstance(prompt_id, str) or not prompt_id.strip():
                raise ValueError("ReplayManifest prompt_id must be non-empty")
            if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
                raise ValueError(
                    f"ReplayManifest prompt digest for {prompt_id!r} must be 64-hex SHA-256"
                )
        object.__setattr__(self, "call_sequence", tuple(self.call_sequence))
        object.__setattr__(
            self,
            "prompt_digests",
            tuple(sorted((str(k), str(v)) for k, v in self.prompt_digests)),
        )

    def _canonical_payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "input_digest": self.input_digest,
            "ka_plan_digest": self.ka_plan_digest,
            "provider": self.provider,
            "model": self.model,
            "model_provider_digest": self.model_provider_digest,
            "policy_version": self.policy_version,
            "policy_digest": self.policy_digest,
            "call_sequence": list(self.call_sequence),
            "call_sequence_digest": self.call_sequence_digest,
            "prompt_digests": [
                {"prompt_id": pid, "sha256": digest}
                for pid, digest in self.prompt_digests
            ],
        }

    def canonical_json(self) -> str:
        return _canonical_json(self._canonical_payload())

    def compute_digest(self) -> str:
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        payload = self._canonical_payload()
        payload["manifest_digest"] = self.compute_digest()
        return payload

    @classmethod
    def from_context(
        cls,
        context: "GovernedContext",
        *,
        policy_version: str = "unknown",
        policy_payload: Any = None,
        prompt_versions: Mapping[str, Mapping[str, str]] | None = None,
    ) -> "ReplayManifest":
        input_payload = {
            "query": context.query or context.request.query_text(),
            "messages": context.request.messages,
            "mode": context.request.mode.value,
            "constraints": context.request.constraints,
            "temperature": context.request.temperature,
            "max_tokens": context.request.max_tokens,
        }
        ka_plan_payload = [
            {
                "layer_id": layer.layer_id,
                "selected_ka_ids": list(layer.selected_ka_ids),
                "ka_plan": layer.ka_plan,
            }
            for layer in context.reasoning.layers
        ]
        model_provider_payload = {
            "provider": context.request.provider,
            "model": context.request.model,
        }
        policy_digest_payload = {
            "policy_version": policy_version,
            "policy": policy_payload,
            "decisions": [
                {
                    "policy_id": d.policy_id,
                    "decision": d.decision,
                    "stage": d.stage,
                    "rule_id": d.rule_id,
                    "flags": sorted(d.flags),
                }
                for d in context.policy_decisions
            ],
        }
        call_sequence = tuple(
            f"{layer.layer_id}:{layer.name}" for layer in context.reasoning.layers
        )
        raw_prompts = (
            prompt_versions
            if prompt_versions is not None
            else context.request.metadata.get("prompt_versions")
        )
        prompt_pairs: list[tuple[str, str]] = []
        if isinstance(raw_prompts, Mapping):
            for pid, meta in sorted(raw_prompts.items(), key=lambda kv: str(kv[0])):
                if isinstance(meta, Mapping) and isinstance(meta.get("sha256"), str):
                    prompt_pairs.append((str(pid), meta["sha256"]))
        return cls(
            input_digest=_sha256_json(input_payload),
            ka_plan_digest=_sha256_json(ka_plan_payload),
            model_provider_digest=_sha256_json(model_provider_payload),
            policy_version=policy_version,
            policy_digest=_sha256_json(policy_digest_payload),
            call_sequence=call_sequence,
            call_sequence_digest=_sha256_json(list(call_sequence)),
            provider=context.request.provider,
            model=context.request.model,
            prompt_digests=tuple(prompt_pairs),
        )


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class GovernedMode(StrEnum):
    """Supported product execution modes."""

    STANDARD = "standard"
    ENHANCED = "enhanced"
    LOCAL_REVIEW = "local_review"
    SIMULATION = "simulation"

    @classmethod
    def normalize(cls, value: Any) -> "GovernedMode":
        normalized = str(value or "standard").strip().lower()
        compatibility = {
            "chat": cls.STANDARD,
            "trace": cls.STANDARD,
            "explain": cls.STANDARD,
            "quad": cls.ENHANCED,
        }
        if normalized in compatibility:
            return compatibility[normalized]
        try:
            return cls(normalized)
        except ValueError as exc:
            raise ValueError(
                f"Unsupported governed execution mode: {normalized}"
            ) from exc


class GovernedFailureKind(StrEnum):
    POLICY_BLOCK = "policy_block"
    VALIDATION_FAILURE = "validation_failure"
    PROVIDER_FAILURE = "provider_failure"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    INTERNAL_FAILURE = "internal_failure"
    CAPABILITY_UNAVAILABLE = "capability_unavailable"


class GovernedStageStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


@dataclass(slots=True)
class GovernedPolicyDecision:
    """Shared typed contract for entry and Layer-8 policy decisions."""

    policy_id: str
    decision: str
    stage: str
    rationale: str | None = None
    flags: list[str] = field(default_factory=list)
    rule_id: str | None = None
    ka_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    decision_version: str = "dle.governed-policy-decision.v1"
    evaluated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        normalized = str(self.decision).strip().lower()
        if normalized not in {"allow", "block"}:
            raise ValueError("GovernedPolicyDecision.decision must be allow or block")
        self.decision = normalized

    @property
    def blocked(self) -> bool:
        return self.decision == "block"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evaluated_at"] = _iso(self.evaluated_at)
        return payload


@dataclass(slots=True)
class GovernedRequest:
    """One admitted request, independent of Flask or SDK transport details."""

    messages: list[dict[str, Any]]
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    contract_version: str = GOVERNED_CONTRACT_VERSION
    mode: GovernedMode = GovernedMode.STANDARD
    source: str = "unknown"
    principal_kind: str = "desktop"
    principal_id: str | None = None
    user_id: int | None = None
    session_id: str | None = None
    api_key_id: str | None = None
    provider: str | None = None
    model: str | None = None
    constraints: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    temperature: float = 0.7
    max_tokens: int = 1024
    created_at: datetime = field(default_factory=_now)
    # Set only by the authenticated queue handler after checking the saved turn.
    saved_retry_message: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.contract_version != GOVERNED_CONTRACT_VERSION:
            raise ValueError(
                f"Unsupported governed contract version: {self.contract_version}"
            )
        self.mode = GovernedMode.normalize(self.mode)
        if not isinstance(self.messages, list) or not self.messages:
            raise ValueError(
                "GovernedRequest.messages must contain at least one message"
            )
        if not any(
            isinstance(message, dict) and message.get("role") == "user"
            for message in self.messages
        ):
            raise ValueError("GovernedRequest requires a user message")
        if not isinstance(self.constraints, dict):
            raise ValueError("GovernedRequest.constraints must be an object")
        if not isinstance(self.metadata, dict):
            raise ValueError("GovernedRequest.metadata must be an object")
        self.max_tokens = max(1, min(int(self.max_tokens or 1024), 128_000))
        self.temperature = max(0.0, min(float(self.temperature), 2.0))
        self.source = str(self.source or "unknown")
        self.principal_kind = str(self.principal_kind or "unknown")

    @classmethod
    def from_gateway(cls, request: Any) -> "GovernedRequest":
        """Adapt the pre-v1 gateway request without allowing a bypass."""

        metadata = dict(getattr(request, "meta", None) or {})
        if getattr(request, "run_ukg_pipeline", True) is False:
            metadata.setdefault("compatibility_warnings", []).append(
                "run_ukg_pipeline=false is deprecated and does not bypass governance"
            )
        source = str(metadata.get("source") or "gateway_compatibility")
        principal_kind = str(
            metadata.get("principal_kind")
            or (
                "external_client" if getattr(request, "api_key_id", None) else "desktop"
            )
        )
        principal_id = metadata.get("principal_id")
        if principal_id is None:
            principal_id = getattr(request, "api_key_id", None) or getattr(
                request, "user_id", None
            )
        return cls(
            messages=list(getattr(request, "messages", None) or []),
            mode=GovernedMode.normalize(getattr(request, "mode", None)),
            source=source,
            principal_kind=principal_kind,
            principal_id=str(principal_id) if principal_id is not None else None,
            user_id=getattr(request, "user_id", None),
            session_id=getattr(request, "session_id", None),
            api_key_id=getattr(request, "api_key_id", None),
            provider=getattr(request, "provider", None),
            model=getattr(request, "model", None),
            constraints=dict(getattr(request, "constraints", None) or {}),
            metadata=metadata,
            temperature=getattr(request, "temperature", 0.7),
            max_tokens=getattr(request, "max_tokens", None) or 1024,
        )

    @property
    def original_trace_id(self) -> uuid.UUID:
        """Correlation used by the first execution, including legacy text IDs."""
        try:
            return uuid.UUID(self.request_id)
        except (TypeError, ValueError, AttributeError):
            return uuid.uuid5(uuid.NAMESPACE_URL, f"dle-request:{self.request_id}")

    def query_text(self) -> str:
        for message in reversed(self.messages):
            if not isinstance(message, dict) or message.get("role") != "user":
                continue
            content = message.get("content", "")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = [
                    str(part.get("text") or "").strip()
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ]
                return " ".join(part for part in parts if part).strip()
        return ""

    @property
    def meta(self) -> dict[str, Any]:
        """Compatibility alias used by the existing policy engine."""

        return self.metadata

    def metadata_envelope(self) -> LayerMetadataEnvelope:
        """Return a validated, immutable view of internal layer handoff keys."""

        return LayerMetadataEnvelope.from_metadata(self.metadata)

    def apply_metadata_envelope(self, envelope: LayerMetadataEnvelope) -> None:
        """Merge typed handoff fields back into ``metadata`` for compatibility."""

        envelope.merge_into(self.metadata)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["mode"] = self.mode.value
        payload["created_at"] = _iso(self.created_at)
        return payload


@dataclass(slots=True)
class SourceRecord:
    """Stable source identity and provenance independent of retrieval rank."""

    source_id: str
    source_type: str
    origin: str | None = None
    title: str | None = None
    author_publisher: str | None = None
    captured_at: str | None = None
    effective_at: str | None = None
    permissions: dict[str, Any] = field(default_factory=dict)
    transformation_chain: list[dict[str, Any]] = field(default_factory=list)
    embedding_revision: str | None = None
    content_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class EvidenceRecord:
    source_id: str
    citation_label: str
    text: str
    source_type: str = "vector"
    title: str | None = None
    score: float | None = None
    content_hash: str | None = None
    locator: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    evidence_id: str | None = None
    source: SourceRecord | None = None
    retrieved_at: str = field(default_factory=lambda: _now().isoformat())
    quality_score: float | None = None
    freshness_score: float | None = None
    provenance_completeness: float | None = None

    def __post_init__(self) -> None:
        self.source_id = str(self.source_id)
        self.citation_label = str(self.citation_label)
        self.text = str(self.text)
        if self.content_hash is None:
            self.content_hash = sha256(self.text.encode("utf-8")).hexdigest()
        if self.source is None:
            self.source = SourceRecord(
                source_id=self.source_id,
                source_type=self.source_type,
                title=self.title,
                content_hash=self.content_hash,
            )
        else:
            self.source.source_id = self.source_id
            self.source.source_type = self.source.source_type or self.source_type
            self.source.content_hash = self.source.content_hash or self.content_hash
            self.source_type = self.source.source_type
            self.title = self.title or self.source.title

    def bind_to_trace(self, trace_id: str) -> str:
        """Assign the stable per-run evidence ID used by claim/citation rows."""

        if self.evidence_id is None:
            self.evidence_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"datalogicengine:{trace_id}:evidence:{self.source_id}:{self.content_hash}",
                )
            )
        return self.evidence_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_id": self.source_id,
            "citation_label": self.citation_label,
            "text": self.text,
            "source_type": self.source_type,
            "title": self.title,
            "score": self.score,
            "content_hash": self.content_hash,
            "locator": dict(self.locator),
            "metadata": dict(self.metadata),
            "source": self.source.to_dict() if self.source else None,
            "retrieved_at": self.retrieved_at,
            "quality_score": self.quality_score,
            "freshness_score": self.freshness_score,
            "provenance_completeness": self.provenance_completeness,
        }


@dataclass(slots=True)
class EvidenceLinkRecord:
    evidence_id: str
    source_id: str
    relationship: str
    rationale: str
    validator_id: str
    score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CitationRecord:
    citation_id: str
    label: str
    evidence_id: str
    source_id: str
    claim_id: str | None = None
    answer_span_start: int | None = None
    answer_span_end: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ClaimRecord:
    claim_id: str
    text: str
    evidence_ids: list[str] = field(default_factory=list)
    status: str = "insufficient"
    confidence: float | None = None
    answer_span_start: int | None = None
    answer_span_end: int | None = None
    claim_type: str = "factual"
    evidence_links: list[EvidenceLinkRecord] = field(default_factory=list)
    citation_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "text": self.text,
            "evidence_ids": list(self.evidence_ids),
            "status": self.status,
            "confidence": self.confidence,
            "answer_span_start": self.answer_span_start,
            "answer_span_end": self.answer_span_end,
            "claim_type": self.claim_type,
            "evidence_links": [link.to_dict() for link in self.evidence_links],
            "citation_ids": list(self.citation_ids),
        }


@dataclass(slots=True)
class ValidatorRecord:
    validator_id: str
    validator_type: str
    version: str
    status: str
    claim_id: str | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    missing_inputs: list[str] = field(default_factory=list)
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GovernanceScoreMeasurement:
    formula_version: str
    value: float | None
    status: str
    components: dict[str, float | None] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    missing_components: list[str] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ConvergenceDecision:
    action: str
    reason: str
    iteration: int
    max_iterations: int
    terminal: bool
    unsupported_claim_ids: list[str] = field(default_factory=list)
    contradicted_claim_ids: list[str] = field(default_factory=list)
    failed_validator_ids: list[str] = field(default_factory=list)
    decision_version: str = "dle-convergence.v1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RefinementDispositionStatus(StrEnum):
    NOT_ENABLED = "not_enabled"
    NOT_NEEDED = "not_needed"
    NOT_MEASURED = "not_measured"
    EXECUTED = "executed"
    BLOCKED = "blocked"
    FAILED = "failed"


@dataclass(slots=True)
class RefinementDisposition:
    """One explicit explanation of whether post-candidate refinement ran."""

    status: RefinementDispositionStatus
    reason: str
    enabled: bool
    measurement_status: str = "not_measured"
    convergence_action: str | None = None
    workflow_status: str | None = None
    step_count: int = 0
    rewrite_performed: bool = False
    schema_version: str = "dle.refinement-disposition.v1"

    @classmethod
    def for_mode(cls, mode: GovernedMode) -> RefinementDisposition:
        if mode is GovernedMode.STANDARD:
            return cls(
                status=RefinementDispositionStatus.NOT_ENABLED,
                reason="standard_mode_provider_budget",
                enabled=False,
            )
        return cls(
            status=RefinementDispositionStatus.NOT_MEASURED,
            reason="candidate_measurement_unavailable",
            enabled=True,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["status"] = self.status.value
        return payload


@dataclass(slots=True)
class GovernedStage:
    name: str
    stage_type: str
    status: GovernedStageStatus = GovernedStageStatus.RUNNING
    stage_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started_at: datetime = field(default_factory=_now)
    completed_at: datetime | None = None
    duration_ms: int | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None

    def finish(
        self,
        status: GovernedStageStatus,
        *,
        outputs: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        self.status = status
        self.completed_at = _now()
        self.duration_ms = max(
            0,
            int((self.completed_at - self.started_at).total_seconds() * 1000),
        )
        if outputs is not None:
            self.outputs = outputs
        if metrics is not None:
            self.metrics = metrics
        self.error_code = error_code

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_id": self.stage_id,
            "stage_name": self.name,
            "ka_id": self.outputs.get("ka_id") or self.name,
            "stage_type": self.stage_type,
            "status": self.status.value,
            "start_time": _iso(self.started_at),
            "end_time": _iso(self.completed_at),
            "duration_ms": self.duration_ms,
            "input": self.inputs,
            "output": self.outputs,
            "metrics": self.metrics,
            "error_code": self.error_code,
        }


@dataclass(slots=True)
class GovernedFailure:
    kind: GovernedFailureKind
    code: str
    message: str
    stage: str
    retryable: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["kind"] = self.kind.value
        return payload


@dataclass(slots=True)
class GovernedLayerState:
    """One causal L1-L10 attempt inside the canonical governed lifecycle."""

    layer_id: str
    name: str
    iteration: int
    stage_id: str
    status: GovernedStageStatus
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    selected_ka_ids: list[str] = field(default_factory=list)
    ka_plan: dict[str, Any] = field(default_factory=dict)
    ka_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    effects: list[dict[str, Any]] = field(default_factory=list)
    trace_links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["status"] = self.status.value
        return payload


@dataclass(slots=True)
class GovernedReasoningState:
    """Typed shared state carried through all ten governed reasoning layers."""

    request_id: str
    trace_id: str
    schema_version: str = "dle.governed-reasoning-state.v1"
    query: str = ""
    coordinate_17: dict[str, Any] = field(default_factory=dict)
    tier: str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    dsqp_profiles: dict[str, Any] = field(default_factory=dict)
    layers: list[GovernedLayerState] = field(default_factory=list)
    candidate: str | None = None
    claims: list[dict[str, Any]] = field(default_factory=list)
    validators: list[dict[str, Any]] = field(default_factory=list)
    confidence_measurement: dict[str, Any] | None = None
    convergence: dict[str, Any] | None = None
    refinement: dict[str, Any] | None = None
    effects: list[dict[str, Any]] = field(default_factory=list)
    trace_links: list[str] = field(default_factory=list)
    release: dict[str, Any] | None = None

    def record_layer(
        self,
        *,
        layer_id: str,
        name: str,
        iteration: int,
        stage: GovernedStage,
        selected_ka_ids: list[str] | None = None,
        ka_plan: dict[str, Any] | None = None,
        ka_results: dict[str, dict[str, Any]] | None = None,
        decisions: list[dict[str, Any]] | None = None,
        effects: list[dict[str, Any]] | None = None,
    ) -> GovernedLayerState:
        layer = GovernedLayerState(
            layer_id=layer_id,
            name=name,
            iteration=iteration,
            stage_id=stage.stage_id,
            status=stage.status,
            inputs=dict(stage.inputs),
            outputs=dict(stage.outputs),
            selected_ka_ids=list(selected_ka_ids or []),
            ka_plan=dict(ka_plan or {}),
            ka_results=dict(ka_results or {}),
            decisions=list(decisions or []),
            effects=list(effects or []),
            trace_links=[stage.stage_id],
        )
        self.layers.append(layer)
        self.trace_links.append(stage.stage_id)
        self.effects.extend(layer.effects)
        return layer

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "request_id": self.request_id,
            "trace_id": self.trace_id,
            "query": self.query,
            "coordinate_17": dict(self.coordinate_17),
            "tier": self.tier,
            "evidence_ids": list(self.evidence_ids),
            "dsqp_profiles": dict(self.dsqp_profiles),
            "layers": [layer.to_dict() for layer in self.layers],
            "candidate": self.candidate,
            "claims": list(self.claims),
            "validators": list(self.validators),
            "confidence_measurement": self.confidence_measurement,
            "convergence": self.convergence,
            "refinement": self.refinement,
            "effects": list(self.effects),
            "trace_links": list(self.trace_links),
            "release": self.release,
        }


@dataclass(slots=True)
class GovernedContext:
    request: GovernedRequest
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    query: str = ""
    stages: list[GovernedStage] = field(default_factory=list)
    evidence: list[EvidenceRecord] = field(default_factory=list)
    claims: list[ClaimRecord] = field(default_factory=list)
    citations: list[CitationRecord] = field(default_factory=list)
    validators: list[ValidatorRecord] = field(default_factory=list)
    confidence_measurement: GovernanceScoreMeasurement | None = None
    convergence_decisions: list[ConvergenceDecision] = field(default_factory=list)
    refinement_cycles: int = 0
    policy_decisions: list[GovernedPolicyDecision] = field(default_factory=list)
    routing: dict[str, Any] = field(default_factory=dict)
    dsqp: dict[str, Any] = field(default_factory=dict)
    truthcore: dict[str, Any] = field(default_factory=dict)
    ka_result_cache: dict[str, Any] = field(default_factory=dict)
    provider_messages: list[dict[str, Any]] = field(default_factory=list)
    provider_call_count: int = 0
    provider_latency_ms: int = 0
    started_monotonic: float = field(default_factory=time.monotonic)
    deadline_at_monotonic: float | None = None
    cancellation_entry: Any = None
    warnings: list[str] = field(default_factory=list)
    lifecycle_transitions: list[dict[str, Any]] = field(default_factory=list)
    lifecycle_failures: list[dict[str, Any]] = field(default_factory=list)
    trace_event_sequence: int = 0
    memory_proposal: Any = None
    reasoning: GovernedReasoningState = field(init=False)
    refinement_disposition: RefinementDisposition = field(init=False)

    def __post_init__(self) -> None:
        # The desktop subscribes to the initial run by request ID. An approved
        # retry keeps that idempotency key but needs its own trace and ledger.
        if self.request.source != "offline_replay":
            self.trace_id = str(self.request.original_trace_id)
        self.reasoning = GovernedReasoningState(
            request_id=self.request.request_id,
            trace_id=self.trace_id,
        )
        self.refinement_disposition = RefinementDisposition.for_mode(self.request.mode)

    def add_stage(
        self, name: str, stage_type: str, inputs: dict[str, Any] | None = None
    ) -> GovernedStage:
        stage = GovernedStage(name=name, stage_type=stage_type, inputs=inputs or {})
        self.stages.append(stage)
        return stage


@dataclass(slots=True)
class GovernedResult:
    trace_id: str
    ok: bool
    status: str
    mode: GovernedMode
    answer: str = ""
    contract_version: str = GOVERNED_CONTRACT_VERSION
    provider_used: str | None = None
    model_used: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    completion: ProviderCompletion | None = None
    confidence: float | None = None
    coordinate: dict[str, Any] | None = None
    tier: str | None = None
    stages: list[GovernedStage] = field(default_factory=list)
    evidence: list[EvidenceRecord] = field(default_factory=list)
    claims: list[ClaimRecord] = field(default_factory=list)
    citations: list[CitationRecord] = field(default_factory=list)
    validators: list[ValidatorRecord] = field(default_factory=list)
    confidence_measurement: GovernanceScoreMeasurement | None = None
    convergence: ConvergenceDecision | None = None
    warnings: list[str] = field(default_factory=list)
    failure: GovernedFailure | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "trace_id": self.trace_id,
            "ok": self.ok,
            "status": self.status,
            "mode": self.mode.value,
            "answer": self.answer,
            "provider_used": self.provider_used,
            "model_used": self.model_used,
            "usage": self.usage,
            "completion": self.completion.to_dict() if self.completion else None,
            "confidence": self.confidence,
            "coordinate": self.coordinate,
            "tier": self.tier,
            "trace": [stage.to_dict() for stage in self.stages],
            "evidence": [item.to_dict() for item in self.evidence],
            "claims": [claim.to_dict() for claim in self.claims],
            "citations": [citation.to_dict() for citation in self.citations],
            "validators": [validator.to_dict() for validator in self.validators],
            "confidence_measurement": self.confidence_measurement.to_dict()
            if self.confidence_measurement
            else None,
            "convergence": self.convergence.to_dict() if self.convergence else None,
            "warnings": list(self.warnings),
            "failure": self.failure.to_dict() if self.failure else None,
            "metadata": dict(self.metadata),
        }
