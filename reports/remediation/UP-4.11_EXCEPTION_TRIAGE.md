# UP-4.11 Exception Triage & Control Freshness Report

- **Branch:** `remediation/phase-4`
- **Scope:** UP-4.11 (`R-10`, `R-13`, `CONC: C-05`, `CONC: C-08`, `NN-R2-18`/`19`)
- **Generated:** 2026-12-31 (uncommitted working-tree evidence; `docs/document-register.json` and `docs/DOCS_VERSION.json` untouched per allowed paths)

## 1. Summary of Changes Made

### `R-10` & `CONC: C-05` — `core/orchestration/master_workflow.py`
- Removed all `try/except ImportError` and `try/except (ImportError, Exception)` wrappers inside `initialize_subsystems()` that swallowed failures and left/set attributes to `None` for: `CoordinateParser`, `KALoader`, `GraphManager`, `UnitedSystemManager`, `SimulationRefinementOrchestrator`, `Layer1EntryEngine`, `Layer2KnowledgeEngine`, and `Layer3ExpertEngine`. Imports and construction now propagate loudly.
- Retained the intentional non-import-failure `None` assignments for `simulation_engine` (Phase 10 disabled), `quad_persona_engine` (legacy stub removed), and `memory_manager` (CR-D3 unavailable), with their original comments.
- Added validated `self.max_iterations` (defaults to `trigger_system.max_refinement_iterations + 2`; rejects booleans, non-ints, and values `< 1` with `ValueError`) and enforced it as a hard bound on the `while not processing_complete:` loop in `execute()`, logging a warning, recording `THRESHOLD_NOT_MET_AFTER_MAX` / `MANUAL_REVIEW_ALERT`, and flagging `requires_review = True` if reached.
- Changed `_step4_run_refinement_engine()` error handler from `result["final_confidence"] = 0.5` to `0.0` so failures are never indistinguishable from moderate confidence.

### `CONC: C-08` & `R-13` — `backend/chat.py` (and `backend/llm_gateway/api.py` check)
- Updated `backend/chat.py::run_async()` to close every `asyncio.new_event_loop()` in `finally:` (`shutdown_asyncgens()`, `set_event_loop(None)`, `loop.close()`), and to offload execution to a single-worker `ThreadPoolExecutor` (preserving `contextvars`) when called from a thread with an already-running event loop.
- Eliminated the pass-only `except Exception: pass` block in `backend/chat.py::add_message()` (line 145) for assistant message embedding storage. Initialized `rag = None`, guarded `if rag is not None:`, narrowed both embedding-storage catches (`(ImportError, RuntimeError, OSError, ValueError, TypeError)` / `(RuntimeError, OSError, ValueError, TypeError)`), logged warnings, and warned when `store_chat_message(...) is False`.
- **Audit finding on `backend/llm_gateway/api.py` (left untouched per scope constraint):** No `# noqa: BLE001` and no pass-only `except Exception` blocks exist in `backend/llm_gateway/api.py`. Both SSE routes (`:1457` OpenAI-compat stream and `:2708` gateway stream) already close their `asyncio.new_event_loop()` in `finally:` (`shutdown_asyncgens()`, `loop.close()`, `asyncio.set_event_loop(None)`). Note that both streams step async generators synchronously inside a per-request WSGI thread via `loop.run_until_complete(gen.__anext__())`; `backend/chat.py` itself has no SSE route.
- **Audit finding on `backend/truth_engine/api.py` (left untouched):** No `# noqa: BLE001` and no pass-only `except Exception` blocks exist. `stream_events` consumes a synchronous iterator (`_truth_link.sse_transport.stream_events`).

### `R-13` — Eliminated `# noqa: BLE001` in Owned Files (9 → 0)
| File | Line (before) | Fix |
|---|---:|---|
| `backend/dmrf/orchestrator.py` | 150 | Narrowed to `(TruthAuditPersistenceError, SQLAlchemyError, OSError, RuntimeError, ValueError, TypeError)` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 69 | Narrowed to `(OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError)` and chained `from e` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 337 | Narrowed to `(ImportError, SQLAlchemyError, OSError, RuntimeError, ValueError, TypeError)` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 340 | Narrowed to `(SQLAlchemyError, OSError, RuntimeError)` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 364 | Narrowed to `(ImportError, SQLAlchemyError, OSError, RuntimeError, ValueError, TypeError)` and added `logger.debug` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 388 | Narrowed to `(ImportError, RuntimeError, AttributeError)` and added `logger.debug` |
| `backend/knowledge_algorithms/ka_master_controller.py` | 410 | Narrowed to `(KAError, ValueError, TypeError, KeyError, RuntimeError, OSError)` |
| `backend/observability/crash_reporting.py` | 87 | Narrowed to `(AttributeError, TypeError, ValueError, RuntimeError)` and added `logger.debug` |
| `backend/observability/crash_reporting.py` | 90 | Narrowed to `(AttributeError, OSError, RuntimeError, TypeError, ValueError)` |

### `NN-R2-18` / `NN-R2-19` — `scripts/document_control.py` & `docs/FILE_INVENTORY.csv`
- Added `_validate_freshness()` to `scripts/document_control.py` (invoked by `validate()`), checking:
  1. Unregistered tracked subpackage `.md` docs under `backend/`, `core/`, `frontend/`, `routes/`, `scripts/`, `sdk/`, `tests/` (currently 11 tracked files; 11/11 registered).
  2. `docs/FILE_INVENTORY.csv` drift against unquoted `git ls-files -z` tracked paths (missing or stale entries).
  3. Stray `reports/ingestion/restart.txt` artifact (not present and not tracked).
- Regenerated `docs/FILE_INVENTORY.csv` via `scripts.generate_docs.generate_inventory()` only (`docs/GENERATED_STRUCTURE.md` untouched): updated from **3260** rows to **3274** tracked files (previously missing 14 tracked files: `.well-known/security.txt`, `backend/prompts/{__init__,async_bridge,registry}.py`, `config/prompt_manifest.v1.json`, `docs/GATEWAY_COMPATIBILITY.md`, `scripts/verify_config_yaml_consumers.py`, `security.txt`, `tests/contract/test_anthropic_provider_parity.py`, `tests/graphql/test_graphql_schema.py`, `tests/unit/{test_config_consolidation,test_config_yaml_authority,test_openapi_parity,test_prompt_version_registry}.py`).
- **Pending register update (outside UP-4.11 allowed paths):** `scripts/document_control.py check` currently reports `Content drift` for 4 registered files — 3 pre-existing from peer Phase 4B tasks (`docs/CI_QUALITY_POLICY.md`, `docs/DMRF_TRUTH_BOUNDARY.md`, `tests/AGENTS.override.md`) plus the regenerated `docs/FILE_INVENTORY.csv`. Refreshing `docs/document-register.json` and `docs/DOCS_VERSION.json` via `scripts/document_control.py update` clears all 4.

## 2. Repo-Wide `# noqa: BLE001` Inventory

- **`backend/` + `core/` count:** **34 → 25** (9 eliminated in UP-4.11 owned files)
- **`scripts/` count:** **6** (unchanged; outside UP-4.11 allowed paths)
- **`sdk/` count:** **2** (unchanged; outside UP-4.11 allowed paths)
- **Total live source sites (`backend/`, `core/`, `scripts/`, `sdk/`):** **33**

### Remaining `backend/` + `core/` Sites (25 — all outside UP-4.11 allowed paths)
1. `backend/governed_execution/l8_security_controls.py:31` — CU-2 fail-closed boundary; cites `tests/governed_execution/test_l8_security_controls.py`
2. `backend/governed_execution/l8_security_controls.py:73` — CU-2 fail-closed boundary; cites `tests/governed_execution/test_l8_security_controls.py`
3. `backend/governed_execution/orchestrator.py:409` — DMRF boundary fails closed
4. `backend/governed_execution/orchestrator.py:3100` — persistence boundary
5. `backend/governed_execution/orchestrator.py:3295` — recorded release dependency
6. `backend/governed_execution/orchestrator.py:3522` — caller-owned callback
7. `backend/governed_execution/refinement.py:172` — typed workflow boundary
8. `backend/governed_execution/ten_layers.py:1293` — required L9 boundary
9. `backend/governed_execution/ten_layers.py:1505` — required L10 boundary
10. `backend/governed_execution/trace_persistence.py:832` — CU-2 post-commit boundary; cites `tests/governed_execution/test_trace_persistence.py`
11. `backend/knowledge_algorithms/controller.py:171` — canonical KA failure boundary
12. `backend/knowledge_algorithms/ka_04_input_validation__normalization.py:116` — KA boundary returns stable failure
13. `backend/knowledge_algorithms/ka_05_query_classification.py:116` — KA boundary returns stable failure
14. `backend/knowledge_algorithms/ka_09_evidence_validation.py:117` — KA boundary returns stable failure
15. `backend/llm_gateway/model_lifecycle.py:659` — parser trust boundary
16. `backend/observability/soak.py:237` — outer observation boundary
17. `backend/observability/soak.py:239` — outer observation boundary
18. `backend/observability/support_bundle.py:336` — unannotated suppression (candidate for future triage)
19. `backend/prompts/async_bridge.py:96` — `BaseException` re-raised on calling thread
20. `backend/routes/dataset_routes.py:197` — CU-2 API boundary; cites `tests/backend/test_dataset_exporter.py`
21. `backend/storage/runtime_migrations.py:112` — `# noqa: BLE001, S112` (candidate for future triage)
22. `backend/truth_engine/truth_core/meta_reasoning_controller.py:289` — retained controller fails closed
23. `backend/truth_engine/truth_core/meta_reasoning_controller.py:540` — optional vector evidence
24. `backend/truth_engine/truth_core/meta_reasoning_controller.py:580` — optional historical database
25. `core/knowledge_algorithm/ka_loader.py:165` — optional legacy memory adapter

### Remaining `scripts/` & `sdk/` Sites (8 — all outside UP-4.11 allowed paths)
1. `scripts/dev_doctor.py:118`
2. `scripts/qualify_object_store_replacement.py:1` (file-level `# ruff: noqa: BLE001, S110`)
3. `scripts/qualify_phase4_data_lifecycle.py:3` (file-level `# ruff: noqa: BLE001, S112`)
4. `scripts/test_smoke.py:29`
5. `scripts/validate_provider_refresh_acceptance.py:148` — normalize arbitrary provider SDK failures
6. `scripts/verify_ka_upgrades.py:117` — verification boundary
7. `sdk/UKG_Python_SDK/ukg_sdk/coordinates17.py:270`
8. `sdk/UKG_Python_SDK/ukg_sdk/coordinates17.py:279`
