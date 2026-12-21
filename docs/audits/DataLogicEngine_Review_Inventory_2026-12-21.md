# DataLogicEngine 4.5.0 review inventory

December 21, 2026 Â· Integrated source with #142 and the gap work order.

Python AST and comment-token scan of 688 files in backend, core, app.py and models.py. Line numbers refer to this snapshot. Counts flag code for review. They do not establish defects or satisfy the CR-D4 disposition gate.

## Long functions (28)

| File | Line | Function | Lines |
|---|---|---|---|
| backend/governed_execution/orchestrator.py | 222 | _execute | 872 |
| backend/governed_execution/orchestrator.py | 1903 | _execute_provider | 621 |
| backend/governed_execution/trace_persistence.py | 144 | persist_governed_trace | 596 |
| backend/ingestion/local_ingestion.py | 272 | ingest_path | 520 |
| backend/simulation/jobs.py | 143 | _execute | 511 |
| backend/governed_execution/retrieval.py | 18 | retrieve_evidence | 378 |
| backend/routes/mcp_routes.py | 1146 | call_tool | 371 |
| backend/dmrf/orchestrator.py | 167 | _apply_canonical_complexity_routing | 344 |
| core/simulation/layer1_entry.py | 32 | __init__ | 327 |
| core/simulation/viewpoint_registry.py | 215 | _load_builtin_profiles | 322 |
| backend/knowledge_algorithms/ka_master_controller.py | 431 | _select_flow | 312 |
| core/simulation/pov_engine.py | 1240 | _generate_component | 302 |
| core/simulation/data_generator.py | 39 | generate_all_axis_data | 300 |
| app.py | 2186 | _register_runtime_callbacks | 294 |
| backend/truth_engine/truth_core/engine.py | 807 | _execute_workflow | 268 |
| backend/routes/api_routes.py | 89 | api_graph | 261 |
| backend/llm_gateway/api.py | 1575 | gateway_chat | 258 |
| backend/governed_execution/ten_layers.py | 428 | l5 | 246 |
| backend/truth_engine/truth_core/engine.py | 1076 | _execute_refinement_step | 243 |
| backend/llm_gateway/api.py | 1329 | openai_compatible_chat_completions | 242 |
| backend/governed_execution/orchestrator.py | 1626 | _qualify_and_commit_memory | 240 |
| backend/governed_execution/ten_layers.py | 761 | l8 | 225 |
| core/simulation/simulation_engine.py | 727 | run_simulation_pass | 224 |
| backend/knowledge_algorithms/selection.py | 751 | execute | 217 |
| backend/governed_execution/ten_layers.py | 987 | l9 | 214 |
| core/simulation/refinement_orchestrator.py | 1133 | _execute_step_8_governance_check | 211 |
| backend/ingestion/reconciliation.py | 155 | _scan_job | 205 |
| backend/simulation/multi_agent_engine.py | 213 | run_simulation | 201 |

## Direct constant returns under Exception (109)

| File | Line |
|---|---|
| app.py | 929 |
| backend/config_manager.py | 119 |
| backend/data_loader.py | 73 |
| backend/data_loader.py | 146 |
| backend/data_loader.py | 191 |
| backend/data_loader.py | 262 |
| backend/data_loader.py | 291 |
| backend/dsqp/dsqp_answer_generator.py | 150 |
| backend/dsqp/dsqp_answer_generator.py | 243 |
| backend/dsqp/dsqp_answer_generator.py | 139 |
| backend/governed_execution/orchestrator.py | 2755 |
| backend/governed_execution/orchestrator.py | 3130 |
| backend/governed_execution/trace_persistence.py | 736 |
| backend/graphql_schema.py | 187 |
| backend/graphql_schema.py | 225 |
| backend/graphql_schema.py | 235 |
| backend/ingestion/local_ingestion.py | 1245 |
| backend/ingestion/local_ingestion.py | 1484 |
| backend/knowledge_algorithms/ka_master_controller.py | 388 |
| backend/knowledge_algorithms/selection.py | 1140 |
| backend/llm_gateway/active_model.py | 240 |
| backend/llm_gateway/gateway.py | 384 |
| backend/llm_gateway/gateway.py | 1316 |
| backend/llm_gateway/governance.py | 88 |
| backend/llm_gateway/governance.py | 103 |
| backend/llm_gateway/governance.py | 366 |
| backend/observability/support_bundle.py | 266 |
| backend/runtime/ownership.py | 32 |
| backend/runtime/ownership.py | 175 |
| backend/runtime/podman_data_plane.py | 404 |
| backend/security/audit_logger.py | 1210 |
| backend/security/compliance_manager.py | 532 |
| backend/security/dpapi_store.py | 39 |
| backend/security/dpapi_store.py | 63 |
| backend/security/secret_resolver.py | 38 |
| backend/security/secret_resolver.py | 50 |
| backend/security/secret_resolver.py | 70 |
| backend/security/secret_resolver.py | 75 |
| backend/security/security_manager.py | 367 |
| backend/security/session_manager.py | 294 |
| backend/security/windows_acl.py | 72 |
| backend/security/windows_acl.py | 105 |
| backend/services/analytics_service.py | 110 |
| backend/services/analytics_service.py | 182 |
| backend/services/analytics_service.py | 256 |
| backend/services/rag_service.py | 156 |
| backend/services/rag_service.py | 171 |
| backend/services/rag_service.py | 566 |
| backend/services/rag_service.py | 720 |
| backend/services/rag_service.py | 734 |
| backend/services/rag_service.py | 770 |
| backend/services/rag_service.py | 111 |
| backend/services/video_service.py | 25 |
| backend/storage/connection_manager.py | 329 |
| backend/storage/connection_manager.py | 361 |
| backend/storage/connection_manager.py | 379 |
| backend/storage/connection_manager.py | 401 |
| backend/storage/connection_manager.py | 425 |
| backend/storage/connection_manager.py | 450 |
| backend/storage/database_manager.py | 189 |
| backend/storage/database_manager.py | 232 |
| backend/storage/database_manager.py | 322 |
| backend/storage/database_manager.py | 163 |
| backend/storage/graph_store.py | 142 |
| backend/storage/graph_store.py | 199 |
| backend/storage/graph_store.py | 213 |
| backend/storage/object_store.py | 255 |
| backend/storage/object_store.py | 328 |
| backend/storage/object_store.py | 343 |
| backend/storage/object_store.py | 429 |
| backend/storage/object_store.py | 440 |
| backend/storage/object_store.py | 482 |
| backend/storage/object_store.py | 518 |
| backend/storage/vector_store.py | 212 |
| backend/storage/vector_store.py | 342 |
| backend/storage/vector_store.py | 353 |
| backend/storage/vector_store.py | 449 |
| backend/storage/vector_store.py | 483 |
| backend/truth_engine/confidence_calculator.py | 89 |
| backend/truth_engine/confidence_calculator.py | 98 |
| backend/truth_engine/confidence_calculator.py | 144 |
| backend/truth_engine/federated_sync.py | 61 |
| backend/truth_engine/truth_gate/trust_validation_gateway.py | 381 |
| backend/truth_engine/truth_link/bus.py | 147 |
| backend/truth_engine/truth_link/bus.py | 205 |
| backend/truth_engine/truth_memory/cache.py | 63 |
| backend/truth_engine/truth_memory/cache.py | 223 |
| backend/truth_engine/truth_memory/cache.py | 239 |
| backend/truth_engine/truth_memory/cache.py | 249 |
| backend/truth_engine/truth_memory/cache.py | 112 |
| backend/truth_engine/truth_memory/commit_service.py | 97 |
| backend/utils/db_migration.py | 21 |
| backend/utils/db_migration.py | 83 |
| core/axes/axis12_location.py | 134 |
| core/axes/axis13_time.py | 180 |
| core/axes/axis1_knowledge.py | 134 |
| core/axes/axis1_knowledge.py | 254 |
| core/persona/quad/persona_loader.py | 109 |
| core/persona/quad/persona_loader.py | 459 |
| core/self_evolving/sekre_engine.py | 449 |
| core/self_evolving/sekre_engine.py | 483 |
| core/simulation/memory_manager.py | 337 |
| core/system/frost_service.py | 295 |
| core/system/persona_construction_service.py | 168 |
| core/system/persona_construction_service.py | 278 |
| core/system/system_initializer.py | 46 |
| core/system/united_system_manager.py | 261 |
| core/system/united_system_manager.py | 297 |
| models.py | 922 |

## Suppression comments (83)

| File | Line | Marker |
|---|---|---|
| app.py | 1 | noqa |
| backend/dmrf/mlflow_tracker.py | 42 | type: ignore |
| backend/dmrf/orchestrator.py | 150 | noqa |
| backend/dsqp/dsqp_answer_generator.py | 139 | noqa |
| backend/dsqp/dsqp_answer_generator.py | 150 | noqa |
| backend/governed_execution/l8_security_controls.py | 31 | noqa |
| backend/governed_execution/l8_security_controls.py | 65 | noqa |
| backend/governed_execution/orchestrator.py | 358 | noqa |
| backend/governed_execution/orchestrator.py | 2234 | noqa |
| backend/governed_execution/orchestrator.py | 2755 | noqa |
| backend/governed_execution/orchestrator.py | 2913 | noqa |
| backend/governed_execution/orchestrator.py | 3130 | noqa |
| backend/governed_execution/refinement.py | 172 | noqa |
| backend/governed_execution/ten_layers.py | 1084 | noqa |
| backend/governed_execution/ten_layers.py | 1264 | noqa |
| backend/governed_execution/trace_persistence.py | 729 | noqa |
| backend/knowledge_algorithms/controller.py | 171 | noqa |
| backend/knowledge_algorithms/ka_04_input_validation__normalization.py | 116 | noqa |
| backend/knowledge_algorithms/ka_05_query_classification.py | 116 | noqa |
| backend/knowledge_algorithms/ka_09_evidence_validation.py | 117 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 69 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 337 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 340 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 364 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 388 | noqa |
| backend/knowledge_algorithms/ka_master_controller.py | 410 | noqa |
| backend/llm_gateway/active_model.py | 101 | noqa |
| backend/llm_gateway/active_model.py | 131 | noqa |
| backend/llm_gateway/active_model.py | 240 | noqa |
| backend/llm_gateway/api.py | 1 | noqa |
| backend/llm_gateway/gateway.py | 1 | noqa |
| backend/llm_gateway/model_lifecycle.py | 659 | noqa |
| backend/llm_gateway/schemas.py | 135 | type: ignore |
| backend/logging_config.py | 1 | noqa |
| backend/observability/crash_reporting.py | 87 | noqa |
| backend/observability/crash_reporting.py | 90 | noqa |
| backend/observability/soak.py | 85 | noqa |
| backend/observability/soak.py | 87 | noqa |
| backend/observability/support_bundle.py | 266 | noqa |
| backend/observability/support_bundle.py | 301 | noqa |
| backend/observability/support_bundle.py | 499 | noqa |
| backend/routes/auth_routes.py | 1 | noqa |
| backend/routes/dataset_routes.py | 197 | noqa |
| backend/routes/simulation_routes.py | 1 | noqa |
| backend/security/secret_resolver.py | 38 | noqa |
| backend/security/secret_resolver.py | 50 | noqa |
| backend/security/secret_resolver.py | 69 | type: ignore |
| backend/security/secret_resolver.py | 75 | noqa |
| backend/storage/database_manager.py | 2 | noqa |
| backend/storage/runtime_migrations.py | 112 | noqa |
| backend/truth_engine/api.py | 32 | type: ignore |
| backend/truth_engine/api.py | 33 | type: ignore |
| backend/truth_engine/api.py | 34 | type: ignore |
| backend/truth_engine/api.py | 35 | type: ignore |
| backend/truth_engine/api.py | 38 | type: ignore |
| backend/truth_engine/api.py | 41 | type: ignore |
| backend/truth_engine/api.py | 44 | type: ignore |
| backend/truth_engine/api.py | 47 | type: ignore |
| backend/truth_engine/api.py | 50 | type: ignore |
| backend/truth_engine/api.py | 53 | type: ignore |
| backend/truth_engine/api.py | 56 | type: ignore |
| backend/truth_engine/api.py | 59 | type: ignore |
| backend/truth_engine/truth_core/meta_reasoning_controller.py | 289 | noqa |
| backend/truth_engine/truth_core/meta_reasoning_controller.py | 540 | noqa |
| backend/truth_engine/truth_core/meta_reasoning_controller.py | 580 | noqa |
| backend/truth_engine/truth_memory/mlflow_tracker.py | 39 | type: ignore |
| core/axes/axis7_compliance.py | 1 | noqa |
| core/coordinate_system.py | 888 | inversion:ok |
| core/knowledge_algorithm/ka_loader.py | 168 | noqa |
| core/mcp/mcp_client.py | 804 | inversion:ok |
| core/simulation/agentic/simulation_graph.py | 17 | inversion:ok |
| core/simulation/layer2_knowledge.py | 335 | inversion:ok |
| core/simulation/refinement_workflow.py | 33 | inversion:ok |
| core/simulation/refinement_workflow.py | 34 | inversion:ok |
| core/simulation/refinement_workflow.py | 37 | inversion:ok |
| core/simulation/simulation_engine.py | 48 | inversion:ok |
| core/simulation/simulation_engine.py | 51 | inversion:ok |
| core/simulation/simulation_engine.py | 54 | inversion:ok |
| core/system/frost_service.py | 292 | inversion:ok |
| core/system/frost_service.py | 306 | inversion:ok |
| core/system/persona_construction_service.py | 156 | inversion:ok |
| core/system/persona_construction_service.py | 185 | inversion:ok |
| core/system/persona_construction_service.py | 225 | inversion:ok |
