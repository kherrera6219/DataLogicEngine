# CI quality policy

| Field | Value |
|---|---|
| Document version | v1.0.3 |
| Last reviewed | 2026-12-31 |
| Applies to | `.github/workflows/ci.yml` |

## Coverage

October 26 repair checkpoint: the refreshed local Python and NPM audits report
zero findings without exceptions. Both Python CI jobs now audit the full lock
without the historical ignore list. The frontend browser job is pinned to
Ubuntu 24.04 for the locked Playwright version. Replacement GitHub security
scans pass on PR #94; final CI/build evidence is tracked in
`docs/audits/CI_CHAT_REPAIR_2026-10-26.md`.

| Context | Policy |
|---|---|
| **CI** (`backend-test`) | Complete `pytest tests/` run with `backend/` and `core/` instrumentation, followed by the independent Python scope gate |
| **CI** (`frontend-build`) | Complete Vitest V8 coverage run with independent statements, branches, functions, and lines gates |
| **Threshold enforcement** | Hard minimum of 80.00% for every scope and metric listed below |

Historical 2026-08-27 4.4.3 coverage measurement (not a current PR #91 measurement):

| Denominator | Result |
|---|---:|
| Python `backend/` | 80.29% |
| Python `backend/security/` | 80.67% |
| Python `core/` | 81.07% |
| Frontend statements | 89.54% (2,474 / 2,763) |
| Frontend branches | 80.69% (1,902 / 2,357) |
| Frontend functions | 86.11% (701 / 814) |
| Frontend lines | 91.36% (2,337 / 2,558) |

Commands:

```powershell
.\.venv311\Scripts\python.exe -m pytest tests -q --cov=backend --cov=core --cov-report=json:coverage-python.json
python scripts/verify_python_coverage.py --report coverage-python.json --minimum 80
npm --prefix frontend run test:coverage
```

There is no truthful single combined application percentage because Python and
V8 use different coverage models. The gate therefore requires each named Python
scope and each V8 metric to pass independently; one strong result cannot conceal
a failing result elsewhere. That clean qualification passed 3,317 Python tests
with 19 skipped and 484 frontend tests. At historical commit `43fd86df...`,
Deploy run `33039993475`, Security run `33039993480`, and CI/CD run
`33039993472` passed; those runs do not establish current-source readiness.

At the 2026-09-27 [PR #91 source checkpoint](https://github.com/kherrera6219/DataLogicEngine/pull/91),
frontend-build, governance, lint, Windows packaging smoke, and npm audit passed.
The [backend-test job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/36345725446/job/108694356022)
stopped at its Python security audit before the test suite, and the separate
[Dependency Security Scan](https://github.com/kherrera6219/DataLogicEngine/actions/runs/36345725461/job/108694356125)
also failed. Both found locked transitive `nltk==3.10.3` affected by
`PYSEC-2026-3740` / `CVE-2026-81726`; this finding is not suppressed. The
[advisory](https://github.com/advisories/GHSA-8mgp-746c-j5xp) lists no patched
version as of this checkpoint. A repository-source merge does not convert
these red gates to green, waive the finding, or approve an installed release.
The 4.4.6 repair removed the NLTK path and the replacement Python/NPM audits
pass without exceptions; the historical failures remain recorded. Production/
public release remains **NO-GO** pending exact-artifact installed qualification
and the other retained release gates.

The post-merge `main` [Deploy run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/36378632388)
is a separate negative test result: its Linux Python suite reported one
failing refinement-workflow test (3,355 passed, 26 skipped). The local Windows
pass alone did not close that result. PR #94's replacement Linux suite passes
the affected module without skipping or weakening it; the original individual
failure cause was not isolated.

## Accessibility (a11y)

| Context | Policy |
|---|---|
| **CI** (`frontend-build` a11y sweep) | **Hard gate** (`continue-on-error: true` removed under UP-5.8 / `OG-13`); runs `npm run test:a11y:ci` across 27 routes in `frontend/scripts/run-a11y-ci.mjs` |
| **Formal ACR/VPAT conformance** | Remains `not_evaluated` / `pending_manual_review` pending Kevin's manual `OG-13` Windows pass (NVDA, keyboard-only, 125–200% DPI, forced-colors, native Electron dialogs); see `docs/ACCESSIBILITY_CONFORMANCE_REPORT.md` |

The frontend CI job installs Playwright Chromium and its system dependencies
before the sweep, and any axe violation now hard-fails the PR build. Historical
report `reports/app-readiness/a11y-ci-report.json` (`2026-08-09T03:12:29.308Z`)
recorded 28 routes with `0` violations prior to merging `/graph` into
`/knowledge?tab=graph`.

Local verification checkpoint (`2026-12-31`): `Push-Location frontend; npm run test:a11y:ci; Pop-Location`
exited `1` because the Playwright Chromium headless shell binary is not
installed on this workstation (`chromium_headless_shell-1248\chrome-headless-shell-win64\chrome-headless-shell.exe`);
`next start` also emitted a warning that `output: standalone` expects
`node .next/standalone/server.js`. Browser automation does not establish formal
accessibility conformance.

## Structural guards (hard in CI)

| Check | Script / test |
|---|---|
| Orphan `.pyc` | `python scripts/scan_orphan_pyc.py --fail-on-orphan` |
| Route uniqueness | `python scripts/verify_route_uniqueness.py` |
| OpenAPI parity | `python -m pytest -q --no-cov tests/unit/test_openapi_parity.py -rE` |
| Import boundary (`core -> backend`) | `python -m pytest -q --no-cov tests/unit/test_import_boundaries.py -rE` |
| Config schema parity | `python scripts/verify_config_schema_parity.py --check` |
| AI system card parity | `python scripts/generate_system_card.py --check` |
| KA runtime authority | `python scripts/verify_ka_runtime_authority.py --no-write` (see Wave 7C follow-up note below) |
| Single governed path | `tests/governed_execution/test_single_path.py` (suite) |
| Security wiring | `tests/security/test_security_module_wiring.py` (suite) |
| PostgreSQL User concurrency (16 cases, zero skips) | `tests/unit/test_user_model_concurrency.py` in `postgres-metering` |

Optional CI hooks (excluded from `docker-build.needs` so default runs without optional services/packages stay green):

| Job | Activation | Purpose |
|---|---|---|
| `contract-fuzz-schemathesis` | `vars.ENABLE_SCHEMATHESIS == 'true'` | Runs `tests/contract/test_api_contract.py -k test_api_contract_property_fuzz` with `RUN_SCHEMATHESIS=1` and asserts zero skips (requires `schemathesis` without modifying production locks) |
| `neo4j-memory-integration` | `vars.ENABLE_NEO4J_CI == 'true'` | Runs `tests/memory/test_unified_memory_service.py -k test_truthcore_reads_and_writes_memory_each_layer` against digest-pinned `neo4j:5.26.28` and asserts zero skips |

## Wave 4B audit & QA checkpoint (2026-12-31 — UP-4.15 / UP-4.16)

- **Frontend `npm audit` (§3.8 premise check):** `npm --prefix frontend audit --audit-level=moderate` verified **0 vulnerabilities across all severities** (`info: 0, low: 0, moderate: 0, high: 0, critical: 0, total: 0`).
- **Production Python lock (`requirements.lock`):** `.\.venv\Scripts\pip-audit.exe -r requirements.lock --desc` reported **No known vulnerabilities found**.
- **Test-only Chroma lock (`requirements-test-chroma.lock`):** `.\.venv\Scripts\pip-audit.exe -r requirements-test-chroma.lock --desc` reported **13 vulnerability entries (8 distinct PYSEC advisories) across 2 packages**, none with a published fix version in the PyPI advisory database as of 2026-12-31:
  - `chromadb==1.5.9`: `PYSEC-2026-311` (2 entries), `PYSEC-2026-3813`, `PYSEC-2026-3814`, `PYSEC-2026-3815`.
  - `orjson==3.13.0`: `PYSEC-2026-4403` (2 entries), `PYSEC-2026-4404` (2 entries), `PYSEC-2026-4405` (2 entries), `PYSEC-2026-4406` (2 entries).
  - Scope note: `requirements-test-chroma.lock` is approved for synthetic tests only and is excluded from `requirements.lock` and packaged desktop artifacts. Hash-lock parity is preserved unchanged.
- **KA contract test hardening (`tests/knowledge_algorithms/test_ka_bulk.py`):** removed `MagicMock` return acceptance, removed no-op `ERROR_STUB` `pass` swallowing, converted all 3 `pytest.skip` calls to `pytest.fail`, and enforced non-empty `dict` results with boolean `success` (plus non-empty `status` or `error` on `success=False`). Verified `398 passed` with zero skips and zero errors.
- **Static analysis expansion (`UP-4.10`):** `mypy 2.4.1` expanded to `backend`, `core`, `app.py`, and `sdk` plus `check_untyped_defs = true` on 9 critical production packages at strict baseline `0` (`config/mypy-baseline.json`); Ruff `select` expanded to `["E4", "E7", "E9", "F", "B"]` with `0` warnings and `1514` files formatted (`BLE`/`UP` staged for Phase 7).
- **Pending external/runtime receipts:**
  - Live paid Anthropic acceptance receipt remains pending an external paid API key run per `OG-04`/`OG-07`.
  - Live PostgreSQL 18.4 execution of `G09.postgresql` (`sql_sent_to_server > 0`) and `tests/unit/test_user_model_concurrency.py` remains pending a PG 18.4 host or GitHub `postgres-metering` CI run (the local Windows workstation has no PG 18.4 installed; port 5432 is bound by another project's `devonz-db` `pgvector/pgvector:pg15` container).
  - Committed production effects for the 57 effect-oriented KAs remain `unverified` pending installed/production receipt evidence; see `reports/remediation/UP-4.15_UP-4.16_QA_STATUS.md`.

## Wave 7C quality & architecture checkpoint (2026-12-31 — UP-7.14 / UP-7.15 / UP-7.17)

### Architecture boundaries (`UP-7.17`)

- **Zero `core -> backend` inversions** and **zero `# inversion:ok` markers in `core/`** (`core/observability/context.py` owns W3C trace context; `core/ports.py` and `backend/core_ports.py` register the 6 lazy adapters).
- **Zero Python import cycles:** `reports/production-readiness/2026/phase-13/python-import-cycles.json` (`680` files, `cycle_count: 0`, `cycles: []`, `parse_errors: []`, `passed: true`).
- **Packaging cleanup:** removed stale `backend.local_model_acceleration` collection entry from `backend.spec`.
- Enforced by `tests/unit/test_import_boundaries.py`.

### Scoped `mypy --strict` and Ruff expansion (`UP-7.14`)

- **Baseline:** `config/mypy-baseline.json` remains `total: 0` across `backend`, `core`, `app.py`, and `sdk`.
- **Strict override (`pyproject.toml`):** `disallow_untyped_defs = true`, `no_implicit_optional = true`, `warn_redundant_casts = true`, `warn_unused_ignores = true`, `check_untyped_defs = true` enabled for `core.ports`, `core.security.*`, `core.observability.*`, `backend.config.*`, `backend.prompts.registry`, `backend.services.hybrid_bm25`, and `backend.governed_execution.layer_contracts` (fixed 6 missing `Iterator[bytes]` / `AsyncIterator[bytes]` return annotations in `core/security/egress_guard.py`; zero `# type: ignore`).
- **Repo-wide `mypy --strict` backlog:** `3,130` error lines measured via `mypy --strict --no-error-summary backend core app.py sdk` (2026-12-31). Future PRs expand strict overrides package-by-package.
- **Ruff (`0.15.0`) active selection:** `["E4", "E7", "E9", "F", "B", "T10", "W605", "PLE"]` (`B904` is already included in `B`). Passes with `0` warnings and `1,540` files formatted.
- **Probed Ruff backlog (deferred to avoid blind mass rewrites):**

| Rule set | Total warnings | Auto-fixable (`--fix`) | Hidden unsafe fixes | Notes |
|---|---:|---:|---:|---|
| `T10` / `W605` / `PLE` / `B904` | 0 | 0 | 0 | Enabled (`B904` via `B`) |
| `PIE` | 33 | 27 | 6 | `PIE790` (21), `PIE807` (6), `PIE810` (6) |
| `C4` | 42 | 19 | 23 | `C420` (19), `C408` (7), `C401` (6), `C405` (6), `C416` (4) |
| `SIM` | 190 | 54 | 49 | Led by `SIM117` (79), `SIM102` (25), `SIM105` (18) |
| `BLE` | 667 | 0 | 0 | `BLE001` blind `except` ratchet target |
| `RUF` | 903 | 410 | 62 | Led by `RUF010` (273), `RUF001` (259), `RUF100` (107), `RUF012` (86) |
| `UP` | 3,664 | 3,327 | 24 | Led by `UP006` (2,097), `UP045` (1,014), `UP035` (369) |

### CI parity gates and workflow pin integrity

- Added three deterministic parity guards in `backend-test` (`.github/workflows/ci.yml`), keeping **100% 40-char SHA action pins** (`105` references, `0` errors via `scripts/verify_workflow_pins.py`):
  - `python scripts/verify_config_schema_parity.py --check` (`pass`: `settings=67 env_template=79 shared=24 child_os=34 doc_tokens=4 issues=0`).
  - `python scripts/generate_system_card.py --check` (`pass`: system card current).
  - `python scripts/verify_ka_runtime_authority.py --no-write` (**follow-up required:** fails after `UP-7.17` moved the `CanonicalKAController` import from `core/knowledge_algorithm/ka_adapter.py` into `backend/core_ports.py`; script check must be updated to recognize `core.ports.resolve_port("ka_runtime")` and `backend/core_ports.py`).

### Live 5-store CI matrix and coverage ratchet target

| Store | CI status |
|---|---|
| PostgreSQL 18.4 | Live in `postgres-metering` (G09 9 cases, gateway admission 6 cases, `test_user_model_concurrency.py` 16 cases; zero skips) |
| Neo4j 5.26.28 | Opt-in job `neo4j-memory-integration` gated on `vars.ENABLE_NEO4J_CI == 'true'` (digest-pinned) |
| ChromaDB | Synthetic-test-only hash-lock `requirements-test-chroma.lock` (excluded from desktop installer; advisories tracked in Wave 4B above) |
| SeaweedFS | Mock/fault-injection chaos tests in default suite; live CI service container not yet enabled |
| Redis | Mock/fault-injection chaos tests in default suite; live CI service container not yet enabled |

- **Coverage ratchet target:** `>=88%` SOTA target; `python-coverage-gate` remains enforced at **`--minimum 80`** pending measured merged Windows + Linux CI coverage proof.

### Phase 7 property, fuzz, chaos, and SOTA test inventory

- `tests/mcp/test_mcp_sota_redteam.py`
- `tests/security/test_guardrails_redteam_sota.py`
- `tests/integration/test_runtime_chaos_fault_injection.py`
- `tests/integration/test_provider_chaos_failover.py`
- `tests/storage/test_memory_crash_fuzz.py`
- `tests/integration/test_windows_concurrency_soak.py`
- `tests/storage/test_hybrid_rag_sota.py`
- `tests/evaluation/test_sota_calibration_ratchet.py`
- `tests/contract/test_multi_surface_parity.py`

## Packaging smoke

Windows job builds the installer and runs `scripts/windows/run_packaging_smoke.ps1`.
Resource presence (backend exe, policies, release JSON) is checked by
`scripts/windows/verify_packaging_resources.ps1` before portable launch smoke.
