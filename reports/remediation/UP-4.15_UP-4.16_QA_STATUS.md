# UP-4.15 / UP-4.16 QA & Dependency Audit Status

Date: 2026-12-31
Branch: `remediation/phase-4`
Host: Windows workstation (`.\.venv\Scripts\python.exe`, `pip-audit 2.10.0`)

This report separates **locally executed** verification from **CI / external-pending** checks. It does not overwrite `reports/evals/algorithm_observations.json` (the coordinator refreshes `CR-D5` after all Wave 4B edits land).

## 1. Locally executed and passed

| Check | Command / Scope | Result |
|---|---|---|
| KA bulk contract suite (hardened) | `.\.venv\Scripts\python.exe -m pytest tests/knowledge_algorithms/test_ka_bulk.py --no-cov -q --tb=short -rE` | See task verification output (199 KAs x 2 scenarios = 398 cases; zero `MagicMock` acceptance, zero `pass` no-ops, zero `pytest.skip`) |
| 57 effect-oriented KA review tests | 56 unique `evidence.effect_review.reference` nodeids across 12 `tests/integration/phase19/` modules (from `reports/production-readiness/2026/phase-19/ka-qualification-matrix.json`) | `56 passed in 2.40s` (0 skipped, 0 failed, 0 errors) |
| Frontend dependency audit (§3.8 premise check) | `npm --prefix frontend audit --audit-level=moderate --json` | `info: 0, low: 0, moderate: 0, high: 0, critical: 0, total: 0` |
| Production Python lock audit | `.\.venv\Scripts\pip-audit.exe -r requirements.lock --desc --progress-spinner off` | `No known vulnerabilities found` |
| Test-only Chroma lock audit | `.\.venv\Scripts\pip-audit.exe -r requirements-test-chroma.lock --desc --progress-spinner off` | 13 vulnerability entries (8 distinct advisories) in 2 packages (details below; hash-lock parity preserved) |

### Effect-oriented KA breakdown (57 canonical IDs)

Source: `reports/production-readiness/2026/phase-19/ka-qualification-matrix.json` (`effect_class: effect_oriented_review_required`).

| Effect port | Count | Source review test status | Committed production effect |
|---|---:|---|---|
| `knowledge_lifecycle_service` | 17 | Passed locally | `unverified` (external/installed receipt pending) |
| `operations_control_service` | 16 | Passed locally | `unverified` (external/installed receipt pending) |
| `knowledge_store_service` | 8 | Passed locally | `unverified` (external/installed receipt pending) |
| `simulation_job_service` | 5 | Passed locally | `unverified` (external/installed receipt pending) |
| `provider_gateway_service` | 4 | Passed locally | `unverified` (external/installed receipt pending) |
| `governed_execution_service` | 2 | Passed locally | `unverified` (external/installed receipt pending) |
| `persona_context_service` | 2 | Passed locally | `unverified` (external/installed receipt pending) |
| `policy_decision_service` | 2 | Passed locally | `unverified` (external/installed receipt pending) |
| `ingestion_service` | 1 | Passed locally | `unverified` (external/installed receipt pending) |
| **Total** | **57** | **56/56 unique review tests passed** | **0/57 committed production receipts verified** |

Note: Source review tests assert proposals, local receipts, or non-mutation invariants — they do not establish committed production operations or installed acceptance (`committed_effect: unverified`, `installed: unverified`).

### `requirements-test-chroma.lock` CVE exposure (test-only lock)

Run against `requirements-test-chroma.lock` without modifying hash-locked dependencies:

- `chromadb==1.5.9` (no fix version listed):
  - `PYSEC-2026-311` (2 entries) — pre-auth code injection via `trust_remote_code=true` on collection create
  - `PYSEC-2026-3814` — authenticated code injection via `trust_remote_code=true` on collection update
  - `PYSEC-2026-3815` — `SimpleRBACAuthorizationProvider` cross-tenant permission bypass
  - `PYSEC-2026-3813` — missing tenant authorization validation across collections
- `orjson==3.13.0` (no fix version listed; noted upstream as unfixed as of 3.13.0):
  - `PYSEC-2026-4403` (2 entries) — 64-bit hash key cache collision in `orjson.loads()`
  - `PYSEC-2026-4404` (2 entries) — heap buffer overflow in `orjson.dumps()` compact list/tuple serializer
  - `PYSEC-2026-4405` (2 entries) — dangling pointer read on released `memoryview` in `orjson.loads()`
  - `PYSEC-2026-4406` (2 entries) — out-of-bounds write in `orjson.dumps()` nested array close bracket

`requirements-test-chroma.lock` is approved for synthetic tests only and is excluded from `requirements.lock` and packaged desktop builds.

## 2. CI / external-pending (not locally verified)

- **PostgreSQL 18.4 live execution (`G09.postgresql`, `sql_sent_to_server > 0`):** Not executed locally. No PostgreSQL 18.4 server or `initdb` is installed on this Windows host. Port `127.0.0.1:5432` is occupied by an unrelated container (`devonz-db`, `pgvector/pgvector:pg15`), port `5433` by `thefactory-app-postgres-1` (`postgres:16`), and `ukg-db` is a stopped `postgres:15-alpine` container (not started or modified).
- **`tests/unit/test_user_model_concurrency.py`:** Locally `16 skipped` on the SQLite desktop default. Wired into `.github/workflows/ci.yml` `postgres-metering` on a private Unix-socket PostgreSQL cluster with a strict JUnit check requiring all 16 cases and zero skips.
- **`tests/unit/test_import_boundaries.py` CI gate:** Wired into `backend-test`; file is authored concurrently by `p4b-arch-cycles` in Wave 4B.
- **Schemathesis contract fuzzing:** Wired as opt-in CI job `contract-fuzz-schemathesis` (`vars.ENABLE_SCHEMATHESIS == 'true'`), excluded from `docker-build.needs`. Not executed locally (`schemathesis` not installed).
- **Neo4j graph-memory integration:** Wired as opt-in CI job `neo4j-memory-integration` (`vars.ENABLE_NEO4J_CI == 'true'`, digest-pinned `neo4j:5.26.28`), excluded from `docker-build.needs`.
- **Live paid Anthropic acceptance receipt (`OG-04` / `OG-07`):** Pending an external paid API key run.
- **`CR-D5` (`reports/evals/algorithm_observations.json`):** Intentionally untouched; coordinator refreshes after all Wave 4B edits land.
