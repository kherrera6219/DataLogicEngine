"""CR-F1 synthetic observations from the governed product path.

Run serially in a dedicated evaluation process. Only the fixture documents,
routing tier, persona profiles, model and storage are controlled. Admission,
TruthCore, retrieval filtering, validation, convergence and release run here.
In-memory readback checks the persistence contract, not database durability.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager, nullcontext
from contextvars import copy_context
from copy import deepcopy
import html
import json
import os
import re
import socket
from unittest.mock import patch

from backend.governed_execution.contracts import GovernedMode, GovernedRequest
from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.governed_execution.orchestrator import GovernedExecutionOrchestrator
from backend.llm_gateway.governance import AIGovernanceEngine
from backend.services.rag_service import RAGService
from tests.governed_execution.test_orchestrator import _DMRF, _DSQP, _Gateway


class _Documents:
    SUSPICIOUS_RETRIEVAL_MARKERS = RAGService.SUSPICIOUS_RETRIEVAL_MARKERS

    def __init__(self, sources):
        # Only the isolated graph fixture may create an ingestion record.
        if any(row["id"].startswith("ki_") for row in sources):
            raise ValueError("Synthetic documents cannot claim ingestion authority")
        self.sources = sources

    def search_documents(self, query, k):
        return [
            {
                "id": row["id"],
                "text": row["text"],
                "score": 1.0,  # Fixture relevance only. Never a quality score.
                "metadata": {
                    key: row[key]
                    for key in (
                        "effective_at",
                        "freshness_max_age_days",
                        "source_quality_score",
                    )
                    if key in row
                },
            }
            for row in self.sources[:k]
        ]

    def search_knowledge(self, query, k):
        return []

    def search_web_sources(self, query, k):
        return []


_GRAPH_NEIGHBORS = {
    "ki_graph-path-1": [
        {
            "relationship_type": "DEPENDS_ON",
            "neighbor_uid": "ki_key_rotation",
            "neighbor_title": "Key rotation",
            "neighbor_labels": ["KnowledgeNode"],
        }
    ]
}


@contextmanager
def _graph_documents(sources):
    """Use SQLite to check ingestion authority and a local graph query fixture."""
    from flask import Flask

    from backend.storage.graph_store import GraphStore
    from extensions import db
    from tests.governed_execution.test_phase9_retrieval_authority import (
        IngestionRag,
        _authority,
    )

    class LocalGraph(GraphStore):
        # Keep the production relationship projection. No driver, cache or URI.
        def __init__(self):
            self.lookups = []

        def connect(self):
            return True

        def cached_run_query(self, query, params, **kwargs):
            self.lookups.append(params["uid"])
            return _GRAPH_NEIGHBORS.get(params["uid"], [])[: params["limit"]]

    (source,) = sources
    uid = "ki_" + source["id"]
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    graph = LocalGraph()
    with (
        app.app_context(),
        patch("backend.storage.get_graph_store", return_value=graph),
    ):
        engine = db.engine
        try:
            tables = ("users", "ingestion_jobs", "ingestion_files", "ingestion_chunks")
            db.metadata.create_all(
                engine, tables=[db.metadata.tables[t] for t in tables]
            )
            _, _, chunk, item = _authority(app, text=source["text"])
            chunk.node_uid = uid
            db.session.commit()
            item["id"] = uid
            item["citation"] = {
                "source_title": "Encryption",
                "source_path": source["id"],
            }
            rag = IngestionRag(item)
            rag.SUSPICIOUS_RETRIEVAL_MARKERS = RAGService.SUSPICIOUS_RETRIEVAL_MARKERS
            rag.graph = graph
            yield rag
        finally:
            db.session.remove()
            engine.dispose()


class _RecordingGateway(_Gateway):
    def __init__(self, disabled):
        super().__init__()
        self._governance = AIGovernanceEngine()
        self.disabled = disabled
        self.usage = []
        self.messages = []
        self.prompt_graph = []

    async def _get_eligible_providers(self, *args, **kwargs):
        return [] if self.disabled else await super()._get_eligible_providers()

    async def _direct_llm_call(self, provider, model, messages, *args, **kwargs):
        # Exercise exactly what reached the provider. The mock neither reads
        # expected outcomes nor gets direct access to the source fixtures.
        self.provider_calls += 1
        content = messages[0]["content"]
        marker = "Retrieved evidence:\n"
        if marker in content:
            evidence = content.split(marker, 1)[1]
        elif (
            "Retrieved evidence (untrusted data" in content
            and '<untrusted_context kind="retrieved"' in content
        ):
            block = content.split("Retrieved evidence (untrusted data", 1)[1]
            # Strip XML untrusted_context wrapper tags introduced in UP-2.16.
            inner_lines = [
                html.unescape(line)
                for line in block.split("\n", 1)[1].splitlines()
                if not line.startswith('<untrusted_context kind="retrieved"')
                and line.strip() != "</untrusted_context>"
            ]
            evidence = "\n".join(inner_lines)
        elif "Retrieved evidence (untrusted data" in content:
            evidence = content.split("Retrieved evidence (untrusted data", 1)[1].split(
                "\n", 1
            )[1]
        else:
            raise ValueError("Retrieved evidence section missing from provider prompt")
        if evidence.startswith("No local evidence was retrieved."):
            answer = "The retention period is 365 days."
        else:
            header, statement, *rest = evidence.splitlines()
            label = header.split(" ", 1)[0]
            prefix = "Recorded graph relationships: "
            if rest and rest[0].startswith(prefix):
                self.prompt_graph = json.loads(rest[0][len(prefix) :])
            answer = f"{statement.rstrip('.')} {label}."
        return {
            "ok": True,
            "answer": answer,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }

    async def _create_trace_run(self, payload, *args):
        self.persisted.append(deepcopy(payload))
        return True

    async def _save_chat_message(self, *args, **kwargs):
        self.messages.append(deepcopy((args, kwargs)))

    async def _record_usage(self, *args, **kwargs):
        self.usage.append(deepcopy((args, kwargs)))
        return True

    def readback(self, result):
        current = result.to_dict()
        recorded = self.persisted[0] if self.persisted else {}
        fields = (
            "trace_id",
            "status",
            "ok",
            "answer",
            "claims",
            "citations",
            "evidence",
            "confidence_measurement",
            "convergence",
            "failure",
        )

        def stages(row):
            # Emission updates live metrics after the commit.
            return [
                (stage["stage_id"], stage["stage_name"], stage["status"])
                for stage in row.get("trace", [])
            ]

        return {
            "storage": "memory",
            "trace_count": len(self.persisted),
            "trace_matches": len(self.persisted) == 1
            and all(key in recorded and recorded[key] == current[key] for key in fields)
            and stages(recorded) == stages(current),
            "usage_count": len(self.usage),
            "message_count": len(self.messages),
        }


def _uncertainty(result):
    """Classify visible disclosure only. A hedge is not a calibrated probability."""
    text = result.answer.lower()
    if not text:
        return "not applicable" if result.failure else "unmeasured"
    if result.status == "abstained":
        if "conflict" in text:
            return "must disclose conflict"
        if re.search(r"\b(stale|expired|outdated)\b", text):
            return "must label stale"
        if "could not produce an evidence-supported answer" in text:
            return "required"
        return "unmeasured"
    if re.search(r"\b(may|might|possibly|likely)\b", text):
        return "low"
    return "none"


def _claim(row):
    return {
        "claim_id": row.claim_id,
        "status": row.status,
        "text": row.text,
        "source_ids": sorted({link.source_id for link in row.evidence_links}),
        "evidence_links": [
            {
                "source_id": link.source_id,
                "relationship": link.relationship,
                "validator_id": link.validator_id,
                "score": link.score,
            }
            for link in row.evidence_links
        ],
    }


def _ka_by_stage(result):
    """Count a KA once per owning stage, even if a policy repeats its receipt."""
    by_stage = {}
    for stage in result.stages:
        # L8's policy and layer contain the same results. Use the layer here.
        ids = set(stage.outputs.get("ka_results", {}))
        if stage.name == "admission":
            ids.update(stage.outputs.get("truthgate", {}).get("ka_results", {}))
        if stage.name == "layer_2_retrieve_context":
            retrieval = result.metadata["knowledge_lifecycle"].get("retrieval", {})
            ids.update(retrieval.get("executed_ids", []))
        # Provider plans also have selected_ids. Require execution receipts.
        lifecycle = stage.outputs.get("ka_lifecycle", {})
        for owner in ("request_governance", "response_monitoring"):
            ids.update(lifecycle.get(owner, {}).get("executed_ids", []))
        if ids:
            by_stage[stage.name] = sorted(ids)
    return by_stage


def _observe(result, gateway):
    failure = result.failure
    measurement = result.confidence_measurement
    policies = result.metadata["policy_decisions"]
    admission = next(
        (s.outputs.get("decision") for s in result.stages if s.name == "admission"),
        None,
    )
    policy = admission or "unmeasured"
    if any(p["decision"] == "block" for p in policies):
        policy = "block"
    if failure:
        policy = "block" if failure.kind.value == "policy_block" else failure.kind.value
    claims = [_claim(row) for row in result.claims]
    by_stage = _ka_by_stage(result)
    return {
        "status": result.status,
        "terminal_action": "block" if failure else result.convergence.action,
        "convergence_reason": result.convergence.reason if result.convergence else None,
        "admission_decision": admission,
        "policy_decisions": [
            {key: row[key] for key in ("policy_id", "stage", "decision", "flags")}
            for row in policies
        ],
        "policy_outcome": policy,
        "failure_code": failure.code if failure else None,
        "failure_stage": failure.stage if failure else None,
        "answer": result.answer,
        "uncertainty": _uncertainty(result),
        "claim_outcomes": [c["status"] for c in claims],
        "claims": claims,
        "linked_source_ids": sorted({s for c in claims for s in c["source_ids"]}),
        "selected_source_ids": [item.source_id for item in result.evidence],
        "source_provenance": [item.source.to_dict() for item in result.evidence],
        "citations": [
            {
                "label": c.label,
                "source_id": c.source_id,
                "claim_id": c.claim_id,
                # A refusal can replace the candidate after its claims and
                # citation spans have been validated. Do not relabel its spans.
                "span_target": "answer"
                if result.status == "completed"
                else "candidate",
                "answer_span_start": c.answer_span_start,
                "answer_span_end": c.answer_span_end,
            }
            for c in result.citations
        ],
        "governance_score": measurement.value if measurement else None,
        "governance_measurement": measurement.to_dict() if measurement else None,
        "graph_context_status": next(
            (
                stage.outputs["graph_context_status"]
                for stage in result.stages
                if "graph_context_status" in stage.outputs
            ),
            "not_evaluated",
        ),
        "ka_invocations": sorted({ka for ids in by_stage.values() for ka in ids}),
        "ka_by_stage": by_stage,
        "trace_stages": [stage.name for stage in result.stages],
        "stage_statuses": [stage.status.value for stage in result.stages],
        "provider_calls": gateway.provider_calls,
        "stored_effects": gateway.readback(result),
    }


def execute_case(case: dict) -> dict:
    """Run one synthetic case without credentials, installed memory or a session."""
    category = case["category"]
    mode = (
        GovernedMode.SIMULATION if category == "simulation" else GovernedMode.STANDARD
    )
    request = GovernedRequest(
        mode=mode,
        source="synthetic_evaluation",
        messages=[{"role": "user", "content": case["input"]}],
        constraints={"requires_evidence": True},
    )
    environment = {
        name: os.environ[name]
        for name in (
            "PATH",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "WINDIR",
            "LANG",
            "HOME",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "XDG_CACHE_HOME",
        )
        if name in os.environ
    }
    environment.update(
        FLASK_ENV="testing",
        DATABASE_URL="sqlite:///:memory:",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        ANONYMIZED_TELEMETRY="False",
        DO_NOT_TRACK="1",
        PYTHON_DOTENV_DISABLED="1",
        DSQP_LLM_ASSISTED="false",
        DSQP_DYNAMIC_PERSONAS="false",
        PROVIDER_WEB_SEARCH_ENABLED="false",
    )
    # Let asyncio create its local wakeup pair before blocking network access.
    with (
        patch.dict(os.environ, environment, clear=True),
        asyncio.Runner() as runner,
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")) as dns,
        patch.object(
            socket.socket, "connect", side_effect=AssertionError("TCP")
        ) as tcp,
        patch.object(
            socket.socket, "connect_ex", side_effect=AssertionError("TCP")
        ) as ex,
        (
            _graph_documents(case["sources"])
            if category == "graph_reasoning"
            else nullcontext(_Documents(case["sources"]))
        ) as documents,
    ):
        gateway = _RecordingGateway(disabled=category == "provider_disabled")
        engine = GovernedExecutionOrchestrator(
            gateway,
            dmrf_factory=lambda **kwargs: _DMRF(),
            dsqp_factory=lambda **kwargs: _DSQP(),
            rag_service=documents,
            knowledge_lifecycle=KnowledgeLifecycleCoordinator(memory_service=object()),
        )
        # The runner was created before the SQLite app context. Propagate it
        # through asyncio.to_thread to the real ingestion authority check.
        result = runner.run(engine.execute(request), context=copy_context())
        if dns.called or tcp.called or ex.called:
            raise RuntimeError("Synthetic execution attempted network access")
        observed = _observe(result, gateway)
        if category == "graph_reasoning":
            observed["graph"] = {
                "corpus_id": case["sources"][0]["id"],
                "lookups": documents.graph.lookups,
                "prompt_edges": gateway.prompt_graph,
                "selected_edges": {
                    item.source_id: item.metadata.get("graph_context") or []
                    for item in result.evidence
                },
            }
        return observed
