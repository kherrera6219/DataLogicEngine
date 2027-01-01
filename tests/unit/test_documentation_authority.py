from __future__ import annotations

from scripts.generate_documentation_authority import (
    ROOT,
    build_inventory,
    load_authority,
    markdown_paths,
)
from scripts.verify_doc_authority import verify as verify_doc_authority
from scripts.verify_documentation_bom import verify as verify_bom
from scripts.verify_engineering_assurance_docs import (
    verify as verify_engineering_assurance_docs,
)
from scripts.verify_product_user_docs import verify as verify_product_user_docs
from scripts.verify_submission_dossier import verify as verify_submission_dossier


def test_collection_rejects_revision_reuse_and_rewritten_history():
    from copy import deepcopy

    from scripts.document_control import REGISTER, read, validate

    current = read(REGISTER.read_bytes())
    modified = deepcopy(current)
    modified["history"][0]["note"] = "Rewritten"
    assert "Prior release history changed" in validate(modified, current)
    modified = deepcopy(current)
    modified["history"].append(deepcopy(current["history"][-1]))
    errors = validate(modified, current)
    assert "Collection releases must increase" in errors
    assert any(error.startswith("Revision did not increase") for error in errors)


def test_collection_rejects_drift_and_unpaired_supersession():
    from scripts.document_control import REGISTER, read, validate

    data = read(REGISTER.read_bytes())
    data["documents"]["DLE-00-001"]["sha256"] = "0" * 64
    data["documents"]["DLE-00-001"]["supersedes"] = []
    errors = validate(data)
    assert "Content drift docs/DOCUMENTATION_STANDARDS.md" in errors
    assert "Invalid supersession DLE-99-001 and DLE-00-001" in errors
    assert "Register differs from release history" in errors


def test_collection_views_match_register():
    from scripts.document_control import REGISTER, read, render

    data = read(REGISTER.read_bytes())
    config = load_authority()
    for path, content in render(data, config, build_inventory(config)).items():
        assert path.read_text(encoding="utf-8") == content, path


def test_navigation_pages_require_a_matching_header():
    from scripts.document_control import REGISTER, read, validate

    data = read(REGISTER.read_bytes())
    data["documents"]["DLE-04-001"]["revision"] = "3.2.1"
    errors = validate(data)
    assert "docs/atlas/README.md: companion header mismatch: Document version" in errors


def test_section_check_finds_renamed_targets_even_if_files_still_exist(
    tmp_path, monkeypatch, capsys
):
    from scripts import verify_docs_references as references

    monkeypatch.setattr(references, "ROOT_DIR", tmp_path)
    (tmp_path / "README.md").write_text(
        "# Start here\n[Local](#start-here) [Guide](Guide.md#api-v1-1)\n",
        encoding="utf-8",
    )
    guide = tmp_path / "Guide.md"
    guide.write_text("# Guide\n## API `v1`\n## API `v1`\n", encoding="utf-8")
    assert references.main() == 0
    guide.write_text(
        "# Guide\n## API `v1`\n```text\n## API v1\n```\n", encoding="utf-8"
    )
    assert references.main() == 1
    assert "missing Markdown section `Guide.md#api-v1-1`" in capsys.readouterr().out


def test_atlas_preserves_decisions_and_citation_targets():
    from scripts.document_control import REGISTER, atlas, read

    page = atlas(read(REGISTER.read_bytes()))
    content = page.split('id="record">', 1)[1].split("</script>", 1)[0]
    cases = {case["id"]: case for case in read(content)["cases"]}
    supported = cases["retrieval-001"]
    assert supported["terminal_action"] == "finalize"
    assert supported["citations"][0]["span_target"] == "answer"
    conflict = cases["contradiction-001"]
    assert conflict["terminal_action"] == "abstain"
    assert conflict["citations"][0]["span_target"] == "candidate"
    assert set(conflict["sources"]) == {"old-policy", "new-policy"}
    assert conflict["measurement"] == "not_measured"
    blocked = cases["injection-001"]
    assert blocked["provider_calls"] == 0
    assert blocked["stages"] == [["admission", "blocked"], ["persistence", "completed"]]
    assert "Key rotation" in cases["graph-001"]["sources"]["ki_graph-path-1"]


def test_atlas_refuses_unreviewed_evidence():
    import pytest

    from scripts.document_control import REGISTER, atlas, read

    data = read(REGISTER.read_bytes())
    data["documents"]["DLE-04-002"]["report_sha256_lf"] = "0" * 64
    with pytest.raises(ValueError, match="changed atlas evidence"):
        atlas(data)


def test_adr_0011_extends_phase16_set_with_two_governance_documents():
    authority = load_authority()
    documents = authority["canonical_documents"]
    assert authority["max_hand_maintained_canonical_documents"] == 32
    assert len(documents) == 32
    assert len({item["id"] for item in documents}) == 32
    assert len({item["path"] for item in documents}) == 32
    expected = {
        "DLE-ROOT-001": "README.md",
        "DLE-ROOT-002": "CHANGELOG.md",
        "DLE-ROOT-003": "SECURITY.md",
        "DLE-ROOT-004": "CONTRIBUTING.md",
        "DLE-ROOT-005": "TODO.md",
        "DLE-ROOT-006": "HANDOFF.md",
        "DLE-PROD-001": "docs/PRODUCT_REQUIREMENTS.md",
        "DLE-USER-001": "docs/USER_GUIDE.md",
        "DLE-USER-002": "docs/INSTALLATION_GUIDE.md",
        "DLE-USER-003": "docs/ADMINISTRATOR_OPERATIONS_GUIDE.md",
        "DLE-USER-004": "docs/TROUBLESHOOTING_SUPPORT_GUIDE.md",
        "DLE-USER-005": "docs/PRIVACY_AI_NOTICE.md",
        "DLE-ENG-001": "docs/ARCHITECTURE.md",
        "DLE-ENG-002": "docs/DATA_ARCHITECTURE.md",
        "DLE-ENG-003": "docs/INTERFACE_INTEGRATION.md",
        "DLE-ENG-004": "docs/SECURITY_ARCHITECTURE.md",
        "DLE-ENG-005": "docs/SOFTWARE_LIFECYCLE_PLAN.md",
        "DLE-ENG-006": "docs/DEVELOPER_GUIDE.md",
        "DLE-ENG-007": "docs/MAINTENANCE_DISASTER_RECOVERY.md",
        "DLE-ASR-001": "docs/REQUIREMENTS_TRACEABILITY.md",
        "DLE-ASR-002": "docs/VERIFICATION_VALIDATION_REPORT.md",
        "DLE-ASR-003": "docs/evaluation/AI_SYSTEM_CARD.md",
        "DLE-ASR-004": "docs/KA_TRUTHCORE_VALIDATION_DOSSIER.md",
        "DLE-ASR-005": "docs/PRIVACY_IMPACT_ASSESSMENT.md",
        "DLE-ASR-006": "docs/ACCESSIBILITY_CONFORMANCE_REPORT.md",
        "DLE-ASR-007": "docs/THIRD_PARTY_SOFTWARE_INDEX.md",
        "DLE-ASR-008": "docs/RELEASE_READINESS_RECORD.md",
        "DLE-EXT-001": "docs/PROFESSIONAL_REVIEW_INDEX.md",
        "DLE-EXT-002": "docs/MICROSOFT_SUBMISSION_DOSSIER.md",
        "DLE-EXT-003": "docs/INDEPENDENT_REVIEW_RECORD.md",
        "DLE-00-001": "docs/DOCUMENTATION_STANDARDS.md",
        "DLE-00-002": "docs/HANDBOOK.md",
    }
    assert {item["id"]: item["path"] for item in documents} == expected
    assert all(item["class"] in authority["document_classes"] for item in documents)


def test_bom_rejects_missing_governance_document():
    authority = load_authority()
    authority["canonical_documents"] = [
        item for item in authority["canonical_documents"] if item["id"] != "DLE-00-002"
    ]
    result = verify_bom(authority, build_inventory(authority))
    assert result["status"] == "fail"
    assert "missing_governance_document:DLE-00-002" in result["errors"]
    assert "canonical_target_count_mismatch:31/32" in result["errors"]


def test_every_root_and_docs_markdown_has_one_disposition():
    inventory = build_inventory(load_authority())
    assert [row["path"] for row in inventory["documents"]] == markdown_paths(ROOT)
    assert inventory["unclassified"] == []
    assert inventory["duplicate_routes"] == []
    assert inventory["status"].endswith("_pass")


def test_every_merge_target_is_in_the_canonical_set():
    authority = load_authority()
    canonical = {item["path"] for item in authority["canonical_documents"]}
    merge_routes = authority["merge_routes"]
    assert merge_routes
    assert all(target in canonical for target in merge_routes)
    assert sum(len(sources) for sources in merge_routes.values()) == 72


def test_no_canonical_document_is_routed_as_historical_or_merge_input():
    authority = load_authority()
    canonical = {item["path"] for item in authority["canonical_documents"]}
    inventory = build_inventory(authority)
    rows = {row["path"]: row for row in inventory["documents"]}
    for path in canonical & set(rows):
        assert rows[path]["disposition"] == "authoritative input"
        assert rows[path]["cap_counted"] is True


def test_existing_canonical_documents_have_controlled_headers():
    result = verify_doc_authority(load_authority())
    assert result["status"] == "pass"
    assert result["existing_canonical_count"] >= 15
    assert result["controlled_header_pass_count"] == result["existing_canonical_count"]
    assert result["planned_canonical_count"] <= 15
    assert result["existing_canonical_count"] + result["planned_canonical_count"] == 32
    assert result["planned_canonical_count"] == 0
    assert result["archive_delete_authorized"] is True


def test_header_must_match_registered_revision_review_and_assurance():
    authority = load_authority()
    authority["documents"]["DLE-00-002"].update(
        revision="99.0.0",
        status="Archived",
        assurance_status="unsupported",
        last_updated="2000-01-01",
    )
    result = verify_doc_authority(authority)
    assert result["status"] == "fail"
    for field in ("revision", "status", "assurance_status", "last_updated"):
        assert f"docs/HANDBOOK.md:register_mismatch:{field}" in result["errors"]


def test_cp16b_product_user_documents_preserve_sources_and_truthful_boundaries():
    result = verify_product_user_docs(load_authority())
    assert result["status"] == "pass"
    assert result["verified_count"] == 5
    assert result["target_count"] == 5
    assert result["archive_delete_authorized"] is True


def test_cp16c_engineering_assurance_documents_preserve_sources_and_boundaries():
    result = verify_engineering_assurance_docs(load_authority())
    assert result["status"] == "pass"
    assert result["verified_count"] == 12
    assert result["target_count"] == 12
    assert result["archive_delete_authorized"] is True


def test_cp16d_e_external_review_records_remain_fail_closed():
    result = verify_submission_dossier(load_authority())
    assert result["status"] == "pass"
    assert result["verified_count"] == 3
    assert result["target_count"] == 3
    assert result["archive_delete_authorized"] is True


def test_cp16f_document_replacement_sources_links_and_retained_evidence_close():
    import json

    from scripts.verify_document_replacement_closure import (
        DEFAULT_BASELINE,
        _git_worktree_blob,
        verify as verify_replacement,
    )

    baseline = json.loads(DEFAULT_BASELINE.read_text(encoding="utf-8"))
    first_record = baseline["records"][0]
    retained_path = ROOT / first_record["archive_path"]
    assert _git_worktree_blob(retained_path, ROOT) == first_record["git_blob"]
    result = verify_replacement(load_authority(), baseline)
    assert result["status"] == "pass"
    assert result["summary"]["source_count"] == 72
    assert result["summary"]["active_source_count"] == 0
    assert result["summary"]["archived_source_count"] == 72
    assert result["summary"]["verified_target_count"] == 18
    assert result["summary"]["unmigrated_link_count"] == 0
    assert result["summary"]["retained_evidence_pass_count"] == 72


def test_document_git_checks_preserve_empty_configuration_values():
    import os
    import subprocess
    import sys

    program = """
import json
import os
from pathlib import Path
from unittest.mock import patch
from scripts.verify_document_replacement_closure import (
    DEFAULT_BASELINE, _git_blob, _git_worktree_blob,
)
root = Path.cwd()
record = json.loads(DEFAULT_BASELINE.read_text(encoding='utf-8'))['records'][0]
relative = record['archive_path']
with patch.dict(os.environ, {
    'GIT_CONFIG_COUNT': '1',
    'GIT_CONFIG_KEY_0': 'credential.helper',
    'GIT_CONFIG_VALUE_0': '',
}):
    assert _git_worktree_blob(root / relative, root) == record['git_blob']
    assert _git_blob(relative, root) == record['git_blob']
"""
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_freshness_guard_catches_unregistered_subpackage_doc_inventory_drift_and_artifact(
    tmp_path,
):
    from scripts.document_control import FILE_INVENTORY_PATH, _validate_freshness

    inv_path = tmp_path / FILE_INVENTORY_PATH
    inv_path.parent.mkdir(parents=True)
    inv_path.write_text(
        "Path,Size_Bytes,Extension,Last_Modified\n"
        "backend\\mod.py,10,.py,2026-12-31 00:00:00 UTC\n"
        "backend\\deleted.py,5,.py,2026-12-31 00:00:00 UTC\n",
        encoding="utf-8",
    )
    stray = tmp_path / "reports/ingestion/restart.txt"
    stray.parent.mkdir(parents=True)
    stray.write_text("leftover", encoding="utf-8")

    tracked = [
        "backend/mod.py",
        "backend/added.py",
        "backend/README.md",
        "frontend/README.md",
    ]
    errors = _validate_freshness(
        {"frontend/README.md"},
        root=tmp_path,
        tracked=tracked,
    )
    assert "Unexpected test artifact reports/ingestion/restart.txt" in errors
    assert "Unregistered subpackage doc backend/README.md" in errors
    assert "Unregistered subpackage doc frontend/README.md" not in errors
    assert any(
        err.startswith(f"{FILE_INVENTORY_PATH} missing 3 tracked file(s):")
        for err in errors
    )
    assert any(
        err.startswith(
            f"{FILE_INVENTORY_PATH} lists 1 stale file(s): backend/deleted.py"
        )
        for err in errors
    )


def test_freshness_guard_passes_when_clean(tmp_path):
    from scripts.document_control import FILE_INVENTORY_PATH, _validate_freshness

    inv_path = tmp_path / FILE_INVENTORY_PATH
    inv_path.parent.mkdir(parents=True)
    inv_path.write_text(
        "Path,Size_Bytes,Extension,Last_Modified\n"
        "backend\\README.md,10,.md,2026-12-31 00:00:00 UTC\n",
        encoding="utf-8",
    )
    assert (
        _validate_freshness(
            {"backend/README.md"},
            root=tmp_path,
            tracked=["backend/README.md"],
        )
        == []
    )
