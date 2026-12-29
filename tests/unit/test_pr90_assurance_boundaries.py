"""PRV-05 and PRV-06. Framework names and passing checks confer no assurance."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pypdf import PdfReader

from backend.compliance.evidence import ComplianceEvidenceError
from backend.reports.compliance import ComplianceFramework, ComplianceReportGenerator

START = datetime(2026, 12, 1, tzinfo=UTC)
END = START + timedelta(days=1)


def _record(index, result):
    return {
        "control_id": f"TEST-{index}",
        "claim_type": "automated_control_check",
        "check_version": "synthetic.v1",
        "executed_at": (START + timedelta(hours=index)).isoformat(),
        "scope": "local_fixture",
        "result": result,
        "evidence_ref": f"check-{index}.json",
        "source_record": f"private-record-{index}",
    }


@pytest.mark.parametrize("framework", list(ComplianceFramework))
@pytest.mark.parametrize(
    "results,overall,measured,rate,display",
    [
        (["passed"], "checks_passed", 1, 1.0, "100.0%"),
        (["passed", "failed"], "checks_failed", 2, 0.5, "50.0%"),
        (["not_measured"], "not_measured", 0, None, "Not measured"),
        (["passed", "not_measured"], "not_measured", 1, 1.0, "100.0%"),
    ],
)
def test_framework_check_results_remain_self_assessment(
    tmp_path, framework, results, overall, measured, rate, display
):
    records = [_record(i, result) for i, result in enumerate(results, start=1)]
    report = ComplianceReportGenerator(tmp_path).generate_report(
        framework, START, END, records
    )
    assert report["framework_map"] == framework.value
    assert report["report_classification"] == "self_assessment_evidence"
    assert report["framework_map_is_certification"] is False
    summary = report["summary"]
    assert summary["certification_claim"] is False
    assert summary["independent_assessment"] is False
    assert summary["overall_result"] == overall
    assert summary["measured_check_count"] == measured
    assert summary["record_count"] == len(records)
    assert summary["pass_rate"] == rate

    with Path(report["pdf_export_path"]).open("rb") as stream:
        text = PdfReader(stream, strict=True).pages[0].extract_text()
    assert f"{framework.value} Control-Map Self-Assessment Evidence" in text
    assert "not an independent audit, attestation, or certification" in text
    assert f"Overall check result {overall}" in text
    assert f"Measured checks {measured}" in text
    assert f"Pass rate {display}" in text
    for record in records:
        assert f"{record['result']} {record['evidence_ref']}" in text
        assert record["source_record"] not in text


@pytest.mark.parametrize("claim", ["certification", "independent_assessment"])
def test_unsupported_assurance_claim_stops_the_whole_export(tmp_path, claim):
    valid = _record(1, "passed")
    invalid = {**_record(2, "passed"), "claim_type": claim}
    reporter = ComplianceReportGenerator(tmp_path)
    with pytest.raises(ComplianceEvidenceError, match="compliance_claim_type_invalid"):
        reporter.generate_report(ComplianceFramework.SOC2, START, END, [valid, invalid])
    assert not list(tmp_path.iterdir())
