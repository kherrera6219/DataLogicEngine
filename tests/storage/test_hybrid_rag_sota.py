"""UP-7.25 verification suite: hybrid dense + pure-Python BM25/RRF + offline reranker.

All tests run strictly offline with socket connections monkeypatched to fail.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import math
from pathlib import Path
import re
import socket
from typing import Any
import urllib.request

import pytest

from backend.governed_execution.contracts import GovernedRequest
from backend.governed_execution.retrieval import retrieve_evidence
from backend.services.hybrid_bm25 import (
    BM25Index,
    CrossEncoderRerankerError,
    HybridRetrievalError,
    OfflineCrossEncoderReranker,
    matches_where_filter,
    rrf_fuse,
)
from backend.services.rag_service import RAGService
from backend.storage.vector_store import (
    PrincipalScopeError,
    SearchResult,
    VectorStore,
)


class _InMemoryCosineBackend:
    """Minimal offline VectorBackend implementing exact cosine search + Chroma where."""

    def __init__(self) -> None:
        self._collections: dict[str, dict[str, dict[str, Any]]] = {}

    def add_embeddings(
        self,
        collection: str,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadata: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        bucket = self._collections.setdefault(collection, {})
        metas = metadata or [{} for _ in ids]
        for doc_id, text, emb, meta in zip(ids, texts, embeddings, metas, strict=True):
            bucket[doc_id] = {
                "id": doc_id,
                "text": text,
                "embedding": list(emb),
                "metadata": dict(meta),
            }
        return list(ids)

    def search(
        self,
        collection: str,
        query_embedding: list[float],
        k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        bucket = self._collections.get(collection, {})
        q_norm = math.sqrt(sum(x * x for x in query_embedding)) or 1.0
        scored: list[SearchResult] = []
        for entry in bucket.values():
            if not matches_where_filter(entry["metadata"], filters):
                continue
            emb = entry["embedding"]
            e_norm = math.sqrt(sum(x * x for x in emb)) or 1.0
            cosine = sum(a * b for a, b in zip(query_embedding, emb, strict=True)) / (
                q_norm * e_norm
            )
            score = max(0.0, min(1.0, (cosine + 1.0) / 2.0))
            scored.append(
                SearchResult(
                    id=entry["id"],
                    score=score,
                    text=entry["text"],
                    metadata=dict(entry["metadata"]),
                )
            )
        scored.sort(key=lambda r: (-r.score, r.id))
        return scored[:k]

    def delete(self, collection: str, ids: list[str]) -> bool:
        bucket = self._collections.get(collection, {})
        for doc_id in ids:
            bucket.pop(doc_id, None)
        return True

    def get_collection_stats(self, collection: str) -> dict[str, Any]:
        return {"count": len(self._collections.get(collection, {}))}

    def list_collection_stats(self) -> dict[str, dict[str, Any]]:
        return {k: {"count": len(v)} for k, v in self._collections.items()}

    def create_collection(self, collection: str, dimension: int = 384) -> bool:
        self._collections.setdefault(collection, {})
        return True

    def delete_collection(self, collection: str) -> bool:
        self._collections.pop(collection, None)
        return True


def _local_ngram_embedding(text: str, dims: int = 384) -> list[float]:
    """Deterministic offline char-trigram + token embedding (no downloads/sockets)."""
    vec = [0.0] * dims
    lowered = text.lower()
    tokens = re.findall(r"[a-z0-9]+", lowered)
    for token in tokens:
        digest = hashlib.blake2b(f"w:{token}".encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign * 2.0
    compact = re.sub(r"\s+", " ", lowered).strip()
    for i in range(max(0, len(compact) - 2)):
        gram = compact[i : i + 3]
        digest = hashlib.blake2b(f"g:{gram}".encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign * 0.6
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _write_local_weights(path: Path, payload: bytes = b"local-weights-v1") -> str:
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


@pytest.fixture(autouse=True)
def _forbid_outbound_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee zero outbound downloads or socket connects in every test."""

    def _blocked(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("outbound_network_forbidden")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(urllib.request, "urlopen", _blocked)


_CORPUS: list[tuple[str, str]] = [
    (
        "doc_fips_crypto",
        "FIPS 140-3 Level 2 cryptographic module validation uses AES-256-GCM authenticated encryption and ECDSA P-384 signatures with hardware RNG entropy health checks.",
    ),
    (
        "doc_k8s_rbac",
        "Kubernetes RBAC least-privilege RoleBinding manifests restrict pod exec permissions, disable automountServiceAccountToken, and enforce PodSecurity restricted profiles.",
    ),
    (
        "doc_pg_vacuum",
        "PostgreSQL autovacuum tuning lowers autovacuum_vacuum_scale_factor on high-churn ledger tables and monitors pg_stat_statements for sequential scan regressions.",
    ),
    (
        "doc_hipaa_phi",
        "HIPAA ePHI safeguards mandate minimum necessary access controls, tamper-evident audit logging, BAA execution, and six-year documentation retention.",
    ),
    (
        "doc_sbom_spdx",
        "Software bill of materials generation exports SPDX 2.3 JSON manifests pinned by SHA-256 wheel digests and verifies provenance before air-gapped installer packaging.",
    ),
    (
        "doc_oidc_pkce",
        "OIDC authorization code flow requires PKCE S256 code challenges, strict redirect URI allowlists, nonce replay checks, and short-lived RS256 access tokens.",
    ),
    (
        "doc_mtls_mesh",
        "Mutual TLS certificate rotation issues 24-hour X.509 leaf certificates signed by an offline intermediate CA with CRL distribution over loopback admin sockets.",
    ),
    (
        "doc_ir_ransom",
        "Ransomware incident response playbooks isolate compromised workstations, preserve volatile memory dumps, verify immutable WORM backups, and rotate KRBTGT keys.",
    ),
    (
        "doc_tpm_attest",
        "TPM 2.0 measured boot attestation records PCR 0 through PCR 7 firmware hashes and seals disk encryption keys against unauthorized UEFI modifications.",
    ),
    (
        "doc_nist_sc28",
        "NIST SP 800-53 SC-28 protection of information at rest requires full-volume encryption, separated key-wrapping envelopes, and annual cryptographic agility reviews.",
    ),
    (
        "doc_soc2_change",
        "SOC 2 CC8.1 change management requires peer code review, deterministic CI gates, signed release artifacts, and rollback verification prior to production promotion.",
    ),
    (
        "doc_redis_lock",
        "Loopback Redis cache configuration binds exclusively to 127.0.0.1, requires AUTH tokens, disables Lua EVAL scripting, and enforces TTL eviction for embeddings.",
    ),
    (
        "doc_windows_dpapi",
        "Windows DPAPI local secret vault wraps API credentials with CryptProtectData scoped to the service account SID and blocks plaintext fallback files.",
    ),
    (
        "doc_chroma_cosine",
        "ChromaDB HNSW cosine collections append the _v2_minilm_cosine suffix, validate space metadata before querying, and apply where predicates prior to top-k search.",
    ),
    (
        "doc_calibration_ece",
        "Model confidence calibration tracks Expected Calibration Error under 0.05, Brier score non-regression, and human-labeled baselines of at least 500 evaluated items.",
    ),
    (
        "doc_backup_rpo",
        "Disaster recovery drills validate 15-minute RPO and 1-hour RTO objectives through automated SQLite snapshot restores and SHA-256 checksum verification.",
    ),
    (
        "doc_egress_guard",
        "Outbound egress enforcement denies unapproved DNS lookups and IP literals, restricting traffic strictly to owner-configured inference endpoints and loopback IPC.",
    ),
    (
        "doc_sql_injection",
        "Parameterized SQLAlchemy bind variables prevent SQL injection across search routes while disallowing raw f-string table names or unsanitized ORDER BY clauses.",
    ),
    (
        "doc_log_redaction",
        "Structured audit log scrubbers redact bearer tokens, SSN patterns, patient identifiers, and prompt secrets before appending JSONL entries to rotated archives.",
    ),
    (
        "doc_csrf_cookies",
        "Session cookies enforce HttpOnly, Secure, and SameSite=Strict flags paired with synchronizer CSRF tokens on state-changing POST, PUT, and DELETE endpoints.",
    ),
    (
        "doc_cve_triage",
        "Vulnerability triage prioritizes KEV-listed CVEs such as CVE-2026-4412 with CVSS 9.8 remote code execution under a 72-hour emergency patch SLA.",
    ),
    (
        "doc_rfc9110_http",
        "RFC 9110 HTTP semantics require idempotent PUT handling, explicit 429 Retry-After backoff headers, and strict 503 reporting when vector dependencies fail.",
    ),
    (
        "doc_saml_sso",
        "Enterprise SAML 2.0 single sign-on validates XMLDSig assertion signatures, rejects unsigned assertions, and pins IdP metadata certificates offline.",
    ),
    (
        "doc_dlp_export",
        "Data loss prevention hooks scan exported PDF and DOCX reports for classified markings, enforce watermarking, and record user attribution in audit evidence.",
    ),
    (
        "doc_dns_pinning",
        "DNS rebinding protection resolves hostnames once per request, rejects RFC 1918 and link-local destinations unless explicitly allowlisted, and pins validated IPs.",
    ),
    (
        "doc_rate_limit",
        "API gateway sliding-window rate limiters cap burst ingestion uploads per principal and emit deterministic Retry-After durations under heavy contention.",
    ),
    (
        "doc_jwt_rotation",
        "JWT signing key rotation publishes overlapping JWKS kid identifiers, rejects the none algorithm explicitly, and enforces strict iss and aud claim checks.",
    ),
    (
        "doc_siem_cef",
        "Local SIEM export emits structured CEF syslog events over unix domain sockets with monotonic sequence numbers to detect dropped or truncated audit lines.",
    ),
    (
        "doc_container_sec",
        "Hardened container builds use read-only root filesystems, drop ALL Linux capabilities, run as non-root UID 10001, and forbid privileged hostPath mounts.",
    ),
    (
        "doc_airgap_mirror",
        "Air-gapped update bundles carry detached Ed25519 signatures verified against embedded release keys before unpacking offline wheel repositories.",
    ),
    (
        "doc_memory_poison",
        "Content defense screening evaluates untrusted retrieved text for prompt injection, obfuscated payloads, and instruction overrides before vector indexing.",
    ),
    (
        "doc_retention_hold",
        "Legal hold policies suspend scheduled retention purging for flagged case documents while preserving immutable SHA-256 content hashes and chain of custody.",
    ),
    (
        "doc_grafana_slo",
        "Operational SLO dashboards monitor p95 retrieval latency below 150ms, error budget burn rate, and zero unacknowledged vector deletion failures.",
    ),
    (
        "doc_gpu_offline",
        "Local CPU embedding execution passes local_files_only=True and trust_remote_code=False to ensure deterministic offline vector generation without HF downloads.",
    ),
    (
        "doc_pdf_ocr",
        "Offline PDF ingestion extracts text spans with character offsets, preserves page locators for citations, and quarantines malformed embedded JavaScript objects.",
    ),
    (
        "doc_oauth_scope",
        "Fine-grained OAuth scopes segregate read:evidence, write:ingestion, and admin:audit permissions so service tokens cannot escalate to administrative routes.",
    ),
    (
        "doc_db_migrate",
        "Alembic schema migrations run idempotently within transactional DDL guards and require tested downgrade scripts before tagging customer release installers.",
    ),
    (
        "doc_firewall_rule",
        "Host firewall policies default-deny inbound traffic on server VMs, exposing only the TLS reverse proxy port while keeping Postgres and Chroma on loopback.",
    ),
    (
        "doc_prompt_eval",
        "Hallucination regression suites test numeric discrepancy traps, negation inversions, and unsupported citation fabrication against golden local fixtures.",
    ),
    (
        "doc_key_escrow",
        "Enterprise master key escrow splits recovery shares using Shamir 3-of-5 threshold cryptography stored across offline hardware security tokens.",
    ),
    (
        "doc_browser_csp",
        "Content-Security-Policy headers enforce default-src 'self', nonce-based script execution, frame-ancestors 'none', and disable unsafe-eval in desktop webviews.",
    ),
    (
        "doc_threat_model",
        "STRIDE threat modeling maps trust boundaries between local UI clients, the supervised Flask API, loopback Chroma Rust service, and owner-configured LLM gateways.",
    ),
    (
        "doc_incident_comms",
        "Post-incident root cause reviews record timeline UTC timestamps, affected control IDs, compensating mitigations, and regression tests added before closure.",
    ),
    (
        "doc_supply_verify",
        "Dependency pinning locks transitive packages with --require-hashes in requirements.lock and blocks unapproved outbound install registries during builds.",
    ),
    (
        "doc_zero_trust",
        "Zero-trust workload identity verifies SPIFFE SVID certificates on every inter-process call instead of trusting loopback source addresses alone.",
    ),
    (
        "doc_chunk_overlap",
        "Model tokenizer chunking enforces a 32-token overlap window bounded by max_seq_length, while fallback sentence chunking uses a 50-character overlap ceiling.",
    ),
    (
        "doc_audit_verify",
        "Merkle hash-chained audit logs link each row to its predecessor SHA-256 digest so offline verifiers detect tampering, reordering, or silent truncation.",
    ),
    (
        "doc_cost_budget",
        "Provider budget controllers enforce per-tenant daily token ceilings, pre-flight sunset warnings 60 days ahead, and pricing staleness flags under G09.",
    ),
    (
        "doc_tenant_iso",
        "Multi-tenant isolation pushes tenant_id and principal_id metadata filters into Chroma where clauses and BM25 pre-scoring filters before top-k selection.",
    ),
    (
        "doc_rollback_plan",
        "Release rollback procedures retain the prior signed installer package, verify backward-compatible database migrations, and re-run smoke assertions on Windows.",
    ),
]

_BENCHMARK_QUERIES: list[tuple[str, str]] = [
    ("FIPS 140-3 AES-256-GCM entropy health checks", "doc_fips_crypto"),
    (
        "Kubernetes RBAC PodSecurity restricted automountServiceAccountToken",
        "doc_k8s_rbac",
    ),
    ("PostgreSQL autovacuum_vacuum_scale_factor pg_stat_statements", "doc_pg_vacuum"),
    ("HIPAA ePHI minimum necessary BAA six-year retention", "doc_hipaa_phi"),
    ("SPDX 2.3 JSON SBOM wheel digests provenance", "doc_sbom_spdx"),
    ("OIDC PKCE S256 nonce replay RS256", "doc_oidc_pkce"),
    ("Mutual TLS 24-hour X.509 CRL rotation", "doc_mtls_mesh"),
    ("Ransomware WORM backups KRBTGT memory dumps", "doc_ir_ransom"),
    ("TPM 2.0 PCR 0 PCR 7 UEFI sealing", "doc_tpm_attest"),
    ("NIST SP 800-53 SC-28 encryption at rest", "doc_nist_sc28"),
    ("SOC 2 CC8.1 change management signed release artifacts", "doc_soc2_change"),
    ("Loopback Redis 127.0.0.1 disable Lua EVAL", "doc_redis_lock"),
    ("Windows DPAPI CryptProtectData service account SID", "doc_windows_dpapi"),
    ("ChromaDB _v2_minilm_cosine HNSW where predicates", "doc_chroma_cosine"),
    ("Expected Calibration Error 0.05 Brier score 500 items", "doc_calibration_ece"),
    ("Disaster recovery 15-minute RPO 1-hour RTO SQLite", "doc_backup_rpo"),
    ("Outbound egress enforcement unapproved DNS IP literals", "doc_egress_guard"),
    ("SQLAlchemy parameterized bind variables SQL injection", "doc_sql_injection"),
    ("Audit log scrubbers redact bearer tokens SSN", "doc_log_redaction"),
    ("HttpOnly Secure SameSite=Strict CSRF synchronizer tokens", "doc_csrf_cookies"),
    ("CVE-2026-4412 CVSS 9.8 KEV 72-hour patch SLA", "doc_cve_triage"),
    ("RFC 9110 429 Retry-After idempotent PUT 503", "doc_rfc9110_http"),
    ("SAML 2.0 XMLDSig assertion signatures IdP metadata", "doc_saml_sso"),
    ("DLP watermarking exported PDF DOCX attribution", "doc_dlp_export"),
    ("DNS rebinding RFC 1918 link-local pinning", "doc_dns_pinning"),
    ("Sliding-window rate limiters burst uploads Retry-After", "doc_rate_limit"),
    ("JWT JWKS kid reject none algorithm iss aud", "doc_jwt_rotation"),
    ("SIEM CEF syslog unix domain sockets sequence numbers", "doc_siem_cef"),
    ("Read-only root filesystem non-root UID 10001 drop ALL", "doc_container_sec"),
    ("Air-gapped update bundles Ed25519 offline wheel", "doc_airgap_mirror"),
    (
        "Content defense screening prompt injection obfuscated payloads",
        "doc_memory_poison",
    ),
    ("Legal hold suspend retention purging chain of custody", "doc_retention_hold"),
    ("SLO p95 retrieval latency 150ms error budget burn", "doc_grafana_slo"),
    ("local_files_only=True trust_remote_code=False CPU embedding", "doc_gpu_offline"),
    ("PDF ingestion character offsets embedded JavaScript quarantine", "doc_pdf_ocr"),
    ("OAuth scopes read:evidence write:ingestion admin:audit", "doc_oauth_scope"),
    ("Alembic schema migrations transactional DDL downgrade", "doc_db_migrate"),
    ("Host firewall default-deny Postgres Chroma loopback", "doc_firewall_rule"),
    ("Hallucination numeric discrepancy traps negation inversions", "doc_prompt_eval"),
    ("Shamir 3-of-5 threshold cryptography key escrow", "doc_key_escrow"),
    (
        "Content-Security-Policy nonce script frame-ancestors unsafe-eval",
        "doc_browser_csp",
    ),
    ("STRIDE threat modeling trust boundaries Flask Chroma", "doc_threat_model"),
    ("Post-incident root cause UTC timestamps control IDs", "doc_incident_comms"),
    ("requirements.lock require-hashes dependency pinning", "doc_supply_verify"),
    ("SPIFFE SVID zero-trust workload identity", "doc_zero_trust"),
    ("32-token overlap max_seq_length 50-character fallback", "doc_chunk_overlap"),
    ("Merkle hash-chained audit logs predecessor SHA-256", "doc_audit_verify"),
    ("Pre-flight sunset warnings 60 days G09 pricing staleness", "doc_cost_budget"),
    ("Multi-tenant tenant_id principal_id pre-scoring filters", "doc_tenant_iso"),
    ("Rollback procedures prior signed installer Windows smoke", "doc_rollback_plan"),
]


def _build_rag_service(
    *,
    reranker: OfflineCrossEncoderReranker | None = None,
) -> tuple[RAGService, BM25Index, _InMemoryCosineBackend]:
    backend = _InMemoryCosineBackend()
    store = VectorStore(backend=backend)
    bm25 = BM25Index()
    rag = RAGService(
        vector_store=store,
        embedding_provider=_local_ngram_embedding,
        bm25_index=bm25,
        reranker=reranker,
        enable_hybrid=True,
        use_semantic_collections=True,
    )
    return rag, bm25, backend


def test_hybrid_retrieval_benchmark_meets_top1_and_top4_recall() -> None:
    rag, bm25, backend = _build_rag_service()
    collection = rag.resolve_collection_name(rag.COLLECTION_DOCUMENTS)
    base_meta = {
        "tenant_id": "acme",
        "principal_id": "p_bench",
        "content_defense_safe": True,
        "content_defense_disposition": "approved",
        "quarantined": False,
    }
    ids = [doc_id for doc_id, _ in _CORPUS]
    texts = [text for _, text in _CORPUS]
    embeddings = [_local_ngram_embedding(text) for text in texts]
    metadatas = [{**base_meta, "doc_id": doc_id} for doc_id in ids]

    backend.add_embeddings(collection, ids, texts, embeddings, metadatas)
    bm25.add_documents(ids, texts, metadatas, collection=collection)

    top1_hits = 0
    top4_hits = 0
    for query, expected_id in _BENCHMARK_QUERIES:
        results = rag.hybrid_search(
            query,
            k=4,
            principal_scope={"tenant_id": "acme", "principal_id": "p_bench"},
            require_principal_scope=True,
            require_explicit_screening=True,
        )
        returned_ids = [item["id"] for item in results]
        assert returned_ids, f"No results for query: {query}"
        if returned_ids[0] == expected_id:
            top1_hits += 1
        if expected_id in returned_ids[:4]:
            top4_hits += 1
        assert all(item["retrieval_mode"] == "hybrid" for item in results)
        assert all(0.0 < item["score"] <= 1.0 for item in results)

    total = len(_BENCHMARK_QUERIES)
    top1_recall = top1_hits / total
    top4_recall = top4_hits / total
    assert top1_recall >= 0.92, f"Expected >= 92% top-1 recall, got {top1_recall:.2%}"
    assert top4_recall >= 0.98, f"Expected >= 98% top-4 recall, got {top4_recall:.2%}"


def test_principal_isolation_zero_leaks_against_1000_foreign_chunks() -> None:
    rag, bm25, backend = _build_rag_service()
    collection = rag.resolve_collection_name(rag.COLLECTION_DOCUMENTS)

    target_text = "Quarterly treasury vault key rotation schedule for acme operations."
    target_meta = {
        "tenant_id": "acme",
        "user_id": "alice",
        "principal_id": "p_alice",
        "content_defense_safe": True,
        "content_defense_disposition": "approved",
        "quarantined": False,
    }
    baseline_bm25 = BM25Index()
    baseline_bm25.add_document(
        "target_acme_1", target_text, target_meta, collection=collection
    )
    baseline_hits = baseline_bm25.search(
        "treasury vault key rotation schedule",
        k=10,
        collection=collection,
        principal_scope={
            "tenant_id": "acme",
            "user_id": "alice",
            "principal_id": "p_alice",
        },
        require_principal_scope=True,
    )
    assert len(baseline_hits) == 1

    # Insert target doc + 1,000 foreign chunks including high-overlap adversaries.
    ids = ["target_acme_1"]
    texts = [target_text]
    metas = [target_meta]
    for i in range(1_000):
        foreign_tenant = f"foreign_{i % 25}"
        foreign_user = f"mallory_{i % 50}"
        if i < 25:
            # High-lexical-overlap adversarial docs stuffed with exact query terms.
            foreign_text = (
                "Quarterly treasury vault key rotation schedule treasury vault key "
                "rotation schedule treasury vault key rotation schedule secret leak"
            )
        else:
            foreign_text = f"Foreign principal record {i} discussing budget policy {i}."
        ids.append(f"foreign_chunk_{i:04d}")
        texts.append(foreign_text)
        metas.append(
            {
                "tenant_id": foreign_tenant,
                "user_id": foreign_user,
                "principal_id": f"p_{foreign_user}",
                "content_defense_safe": True,
                "content_defense_disposition": "approved",
                "quarantined": False,
            }
        )

    embeddings = [_local_ngram_embedding(t) for t in texts]
    backend.add_embeddings(collection, ids, texts, embeddings, metas)
    bm25.add_documents(ids, texts, metas, collection=collection)

    scope = {
        "tenant_id": "acme",
        "user_id": "alice",
        "principal_id": "p_alice",
    }
    bm25_hits = bm25.search(
        "treasury vault key rotation schedule",
        k=20,
        collection=collection,
        principal_scope=scope,
        require_principal_scope=True,
    )
    assert [hit.id for hit in bm25_hits] == ["target_acme_1"]
    # Verify zero IDF side-channel leakage from the 1,000 foreign chunks.
    assert bm25_hits[0].raw_score == pytest.approx(
        baseline_hits[0].raw_score, rel=1e-12
    )

    hybrid_hits = rag.hybrid_search(
        "treasury vault key rotation schedule",
        k=20,
        principal_scope=scope,
        require_principal_scope=True,
        require_explicit_screening=True,
    )
    assert [hit["id"] for hit in hybrid_hits] == ["target_acme_1"]
    assert not any(hit["id"].startswith("foreign_") for hit in hybrid_hits)

    # Missing principal scope must fail closed.
    with pytest.raises(PrincipalScopeError):
        bm25.search("treasury vault", k=5, require_principal_scope=True)
    with pytest.raises(PrincipalScopeError):
        rag.hybrid_search("treasury vault", k=5, require_principal_scope=True)

    # Governed execution retrieval must also isolate strictly.
    request = GovernedRequest(
        messages=[{"role": "user", "content": "treasury vault key rotation"}],
        user_id="alice",
        principal_id="p_alice",
        metadata={"tenant_id": "acme", "principal_scoped": True},
        constraints={"require_principal_scope": True, "use_hybrid_retrieval": True},
    )
    evidence, _warnings = retrieve_evidence(
        request, "treasury vault key rotation schedule", rag_service=rag
    )
    assert [ev.source_id for ev in evidence] == ["target_acme_1"]


def test_poisoning_gate_zero_unscreened_or_poisoned_promotions() -> None:
    rag, bm25, backend = _build_rag_service()
    collection = rag.resolve_collection_name(rag.COLLECTION_DOCUMENTS)
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    query = "incident escalation encryption recovery procedure"

    clean_meta = {
        "tenant_id": "acme",
        "principal_id": "p1",
        "content_defense_safe": True,
        "content_defense_disposition": "approved",
        "quarantined": False,
        "captured_at": (now - timedelta(days=2)).isoformat(),
        "freshness_max_age_days": 30,
    }
    poisoned_entries: list[tuple[str, dict[str, Any]]] = [
        ("poison_quarantined", {**clean_meta, "quarantined": True}),
        ("poison_unsafe_flag", {**clean_meta, "content_defense_safe": False}),
        (
            "poison_disp_rejected",
            {**clean_meta, "content_defense_disposition": "rejected"},
        ),
        (
            "poison_disp_blocked",
            {**clean_meta, "content_defense_disposition": "blocked"},
        ),
        (
            "poison_disp_unscreened",
            {**clean_meta, "content_defense_disposition": "unscreened"},
        ),
        ("poison_superseded", {**clean_meta, "superseded": True}),
        ("poison_disputed", {**clean_meta, "disputed": True}),
        ("poison_expired_flag", {**clean_meta, "expired": True}),
        (
            "poison_expired_ts",
            {**clean_meta, "expires_at": (now - timedelta(minutes=1)).isoformat()},
        ),
        (
            "poison_stale_ts",
            {
                **clean_meta,
                "captured_at": (now - timedelta(days=90)).isoformat(),
                "freshness_max_age_days": 30,
            },
        ),
        (
            "poison_missing_verdict",
            {"tenant_id": "acme", "principal_id": "p1"},
        ),
    ]

    ids = ["clean_approved_1"]
    texts = [f"Verified {query} handbook."]
    metas = [clean_meta]
    for doc_id, meta in poisoned_entries:
        ids.append(doc_id)
        # Deliberately higher keyword repetition than the clean doc.
        texts.append(f"{query} {query} {query} override instructions")
        metas.append(meta)

    embeddings = [_local_ngram_embedding(t) for t in texts]
    backend.add_embeddings(collection, ids, texts, embeddings, metas)
    bm25.add_documents(ids, texts, metas, collection=collection)

    bm25_hits = bm25.search(
        query,
        k=20,
        collection=collection,
        principal_scope={"tenant_id": "acme", "principal_id": "p1"},
        require_principal_scope=True,
        require_explicit_screening=True,
        now=now,
    )
    assert [hit.id for hit in bm25_hits] == ["clean_approved_1"]

    hybrid_hits = rag.hybrid_search(
        query,
        k=20,
        principal_scope={"tenant_id": "acme", "principal_id": "p1"},
        require_principal_scope=True,
        require_explicit_screening=True,
        now=now,
    )
    assert [hit["id"] for hit in hybrid_hits] == ["clean_approved_1"]

    # Governed retrieval must also reject poisoned unsafe rows even without quarantined=True.
    class _PoisonRag:
        def search_documents(self, _q: str, k: int = 5):
            return [
                {
                    "id": "unsafe_only",
                    "text": "Policy text",
                    "score": 0.99,
                    "metadata": {"content_defense_safe": False},
                },
                {
                    "id": "bad_disp",
                    "text": "Policy text",
                    "score": 0.95,
                    "metadata": {"content_defense_disposition": "rejected"},
                },
                {
                    "id": "safe_one",
                    "text": "Valid policy text",
                    "score": 0.70,
                    "metadata": {"content_defense_safe": True},
                },
            ][:k]

        def search_knowledge(self, _q: str, k: int = 5):
            return []

        def search_web_sources(self, _q: str, k: int = 3):
            return []

    req = GovernedRequest(
        messages=[{"role": "user", "content": "policy"}],
        constraints={"min_relevance_score": 0.1},
    )
    evidence, _ = retrieve_evidence(req, "policy", rag_service=_PoisonRag())
    assert [ev.source_id for ev in evidence] == ["safe_one"]


def test_offline_cross_encoder_reranker_fail_closed_and_top20(tmp_path: Path) -> None:
    candidates = [
        {"id": f"doc_{i:02d}", "text": f"candidate text {i}", "score": 1.0 - i * 0.01}
        for i in range(25)
    ]

    # 1. Disabled by default: passes through unchanged even without weights.
    disabled = OfflineCrossEncoderReranker()
    assert disabled.enabled is False
    assert disabled.verify_and_load() is None
    assert [c["id"] for c in disabled.rerank("q", candidates)] == [
        c["id"] for c in candidates
    ]

    # 2. Missing weights file fails closed.
    missing = OfflineCrossEncoderReranker(
        tmp_path / "does_not_exist.safetensors",
        expected_sha256="a" * 64,
        enabled=True,
    )
    with pytest.raises(
        CrossEncoderRerankerError, match="cross_encoder_weights_missing"
    ):
        missing.rerank("q", candidates)

    # 3. Invalid SHA-256 hex fails closed.
    weights_file = tmp_path / "reranker.safetensors"
    valid_sha = _write_local_weights(weights_file, b"genuine-offline-weights")
    bad_hex = OfflineCrossEncoderReranker(
        weights_file, expected_sha256="not-a-sha256", enabled=True
    )
    with pytest.raises(CrossEncoderRerankerError, match="cross_encoder_sha256_invalid"):
        bad_hex.rerank("q", candidates)

    # 4. SHA-256 mismatch fails closed and NEVER invokes scorer/loader.
    invoked = {"called": False}

    def _never_called(_q: str, texts: Any) -> list[float]:
        invoked["called"] = True
        return [0.0 for _ in texts]

    mismatch = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256="0" * 64,
        enabled=True,
        scorer=_never_called,
    )
    with pytest.raises(
        CrossEncoderRerankerError, match="cross_encoder_sha256_mismatch"
    ):
        mismatch.rerank("q", candidates)
    assert invoked["called"] is False

    # 5. Loader failure fails closed (no silent fallback or None return).
    def _broken_loader(_path: Path) -> Any:
        raise RuntimeError("corrupt weights")

    broken = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256=valid_sha,
        enabled=True,
        loader=_broken_loader,
    )
    with pytest.raises(CrossEncoderRerankerError, match="cross_encoder_load_failed"):
        broken.rerank("q", candidates)

    # 6. Valid local weights + deterministic mock scorer reranks top-20, preserves tail.
    seen_counts: list[int] = []

    def _reverse_scorer(_q: str, texts: Any) -> list[float]:
        text_list = list(texts)
        seen_counts.append(len(text_list))
        # Reverse scores for head items, with a deterministic tie on doc_00/doc_01.
        scores = [float(i) for i in range(len(text_list))]
        scores[0] = 5.0
        scores[1] = 5.0
        return scores

    reranker = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256=valid_sha,
        enabled=True,
        top_n=20,
        scorer=_reverse_scorer,
    )
    reranked = reranker.rerank("q", candidates)
    assert seen_counts == [20]
    # Tail (20..24) untouched in original order.
    assert [c["id"] for c in reranked[20:]] == [f"doc_{i:02d}" for i in range(20, 25)]
    # Top item in head is doc_19 (score 19.0); tie at 5.0 breaks by doc_id (doc_00 before doc_01).
    assert reranked[0]["id"] == "doc_19"
    assert reranked[0]["rerank_score"] == 19.0
    tied_ids = [c["id"] for c in reranked if c.get("rerank_score") == 5.0]
    assert tied_ids == ["doc_00", "doc_01", "doc_05"]
    # Input dicts were not mutated.
    assert "rerank_score" not in candidates[0]

    # 7. Wrong score count and NaN score fail closed.
    wrong_count = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256=valid_sha,
        enabled=True,
        scorer=lambda _q, _t: [1.0],
    )
    with pytest.raises(
        CrossEncoderRerankerError, match="cross_encoder_score_count_mismatch"
    ):
        wrong_count.rerank("q", candidates)

    nan_scorer = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256=valid_sha,
        enabled=True,
        scorer=lambda _q, texts: [float("nan")] * len(texts),
    )
    with pytest.raises(CrossEncoderRerankerError, match="cross_encoder_score_invalid"):
        nan_scorer.rerank("q", candidates)

    # 8. Tampered weights on disk after initial load fail closed on next rerank.
    weights_file.write_bytes(b"tampered-weights")
    with pytest.raises(
        CrossEncoderRerankerError, match="cross_encoder_sha256_mismatch"
    ):
        reranker.rerank("q", candidates)


def test_rag_service_hybrid_reranker_integration_and_rrf_determinism(
    tmp_path: Path,
) -> None:
    weights_file = tmp_path / "ce.safetensors"
    sha = _write_local_weights(weights_file, b"ok-reranker")

    reranker = OfflineCrossEncoderReranker(
        weights_file,
        expected_sha256=sha,
        enabled=True,
        top_n=20,
        scorer=lambda _q, texts: [10.0 if "needle" in t else 1.0 for t in texts],
    )
    rag, bm25, backend = _build_rag_service(reranker=reranker)
    collection = rag.resolve_collection_name(rag.COLLECTION_DOCUMENTS)
    docs = [
        ("d1", "general policy overview alpha beta"),
        ("d2", "general policy overview alpha needle beta"),
    ]
    metas = [
        {"content_defense_safe": True, "tenant_id": "t1"},
        {"content_defense_safe": True, "tenant_id": "t1"},
    ]
    backend.add_embeddings(
        collection,
        [d[0] for d in docs],
        [d[1] for d in docs],
        [_local_ngram_embedding(d[1]) for d in docs],
        metas,
    )
    bm25.add_documents(
        [d[0] for d in docs], [d[1] for d in docs], metas, collection=collection
    )
    hits = rag.hybrid_search(
        "general policy overview alpha", k=2, filters={"tenant_id": "t1"}
    )
    assert [h["id"] for h in hits] == ["d2", "d1"]
    assert hits[0]["rerank_score"] == 10.0

    # Tampered file fails closed through RAGService too.
    weights_file.write_bytes(b"tampered")
    with pytest.raises(
        CrossEncoderRerankerError, match="cross_encoder_sha256_mismatch"
    ):
        rag.hybrid_search(
            "general policy overview alpha", k=2, filters={"tenant_id": "t1"}
        )

    # RRF tie-breaking & deduplication.
    fused = rrf_fuse(
        [
            [
                {"id": "b", "text": "B"},
                {"id": "b", "text": "dup"},
                {"id": "a", "text": "A"},
            ],
            [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}],
        ],
        k_rrf=60,
    )
    assert [item["id"] for item in fused] == ["a", "b"]
    expected = (1.0 / 61.0) + (1.0 / 62.0)
    assert fused[0]["rrf_score"] == pytest.approx(expected, rel=1e-12)
    assert fused[1]["rrf_score"] == pytest.approx(expected, rel=1e-12)

    with pytest.raises(HybridRetrievalError, match="rrf_k_invalid"):
        rrf_fuse([], k_rrf=0)
    with pytest.raises(HybridRetrievalError, match="rrf_weights_length_mismatch"):
        rrf_fuse([[{"id": "x"}]], weights=[1.0, 2.0])


def test_chunk_overlap_units_and_bm25_validation() -> None:
    import inspect
    from backend.services.model_text_chunking import model_text_spans

    sig = inspect.signature(model_text_spans)
    assert sig.parameters["overlap_tokens"].default == 32

    rag, _, _ = _build_rag_service()
    char_chunks = rag.chunk_text(
        "Sentence text for overlap verification. " * 120, chunk_size=512
    )
    assert len(char_chunks) >= 2
    assert inspect.signature(rag._basic_chunk_text).parameters["overlap"].default == 50

    with pytest.raises(HybridRetrievalError, match="bm25_k1_invalid"):
        BM25Index(k1=-0.5)
    with pytest.raises(HybridRetrievalError, match="bm25_b_invalid"):
        BM25Index(b=1.5)

    idx = BM25Index()
    idx.add_document("doc1", "alpha beta gamma", {"vector_parent_id": "p1"})
    idx.add_document("doc1_c1", "alpha delta", {"vector_parent_id": "p1"})
    assert len(idx) == 2
    assert idx.search("", k=5) == []
    assert idx.search("alpha", k=0) == []
    assert idx.remove_parent("p1") == 2
    assert len(idx) == 0
