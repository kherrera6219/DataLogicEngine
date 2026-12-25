"""CP19-E. Verify detection and propagation through the registered owner."""

import pytest

from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from tests.integration.phase19.test_truthcore_l6_l8 import _inputs


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("Control is enabled", "Control is not enabled", True),
        ("Control is enabled", "Control is disabled", True),
        (
            "The policy requires encryption at rest.",
            "The policy prohibits encryption at rest.",
            True,
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for 90 days.",
            True,
        ),
        ("Encryption is required.", "Encryption is not required.", True),
        ("Backups run daily.", "Backups run daily.", False),
        ("Access is enabled.", "Access is enabled. No delay is expected.", False),
        ("Access is enabled.", "Access is enabled now.", False),
        ("Logging is not enabled.", "Logging is not enabled.", False),
        ("Access is enabled.", "Remote access is disabled.", False),
        ("The policy requires A.", "The policy prohibits B.", False),
        (
            "Logs must be retained for at least 30 days.",
            "Logs must be retained for at least 90 days.",
            False,
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for 30 hours.",
            False,
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for 30.0 days.",
            False,
        ),
        (
            "A is disabled unless B is enabled.",
            "A is enabled unless C is enabled.",
            False,
        ),
        ("", "No delay.", False),
    ],
)
def test_conflicts_reach_only_affected_dependents(left, right, expected, reverse):
    inputs = _inputs()
    if reverse:
        left, right = right, left
    inputs["KA-026"]["findings"] = [
        {"id": "a", "content": left},
        {"id": "b", "content": right},
    ]
    result = KnowledgeLifecycleCoordinator().execute_operation_sync(
        owner="truthcore_l6_l8",
        operation="evidence_confidence_entropy",
        requested_ids=list(inputs),
        ka_inputs=inputs,
        request_id="stage2-compare",
        run_id="stage2-propagation",
        max_effects=8,
        principal_id="owner-1",
        service_capabilities={"governed_execution_service"},
    )
    assert result.ok
    detection = result.results["KA-026"]["output"]
    impact = result.results["KA-1042"]["output"]
    assert detection["corrections_applied"] == 0
    assert detection["has_contradictions"] is expected
    assert impact["dependencies_consumed"] == ["KA-026"]
    paths = impact["affected_paths"]
    assert [path["path"] for path in paths] == ([["a", "release"]] if expected else [])
    if expected:
        (conflict,) = detection["conflicts"]
        assert (conflict["f1_id"], conflict["f2_id"]) == ("a", "b")
