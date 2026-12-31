"""PRV-05 and PRV-06. Framework names and passing checks confer no assurance."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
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


@pytest.mark.parametrize(
    "instant",
    [
        START - timedelta(seconds=1),
        END + timedelta(seconds=1),
        START - timedelta(microseconds=1),
        END + timedelta(microseconds=1),
    ],
)
def test_outside_observation_refuses_whole_report(tmp_path, instant):
    records = [_record(1, "passed"), {**_record(2, "passed"), "executed_at": instant}]
    with pytest.raises(
        ComplianceEvidenceError, match="compliance_evidence_outside_period"
    ):
        ComplianceReportGenerator(tmp_path).generate_report(
            ComplianceFramework.SOC2, START, END, records
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("start,end", [(END, START), (None, END), (START, None)])
def test_invalid_period_never_produces_a_pdf(tmp_path, start, end):
    with pytest.raises(ValueError, match="compliance_report_period_invalid"):
        ComplianceReportGenerator(tmp_path).generate_report(
            ComplianceFramework.SOC2, start, end, []
        )
    assert not list(tmp_path.iterdir())


def test_inclusive_boundaries_and_times_on_continued_pages(tmp_path):
    first = "2026-11-30T16:00:00-08:00"
    last = "2026-12-02T05:30:00+05:30"
    records = [
        {**_record(1, "passed"), "executed_at": first, "evidence_ref": "日" * 512},
        {**_record(2, "failed"), "executed_at": last},
    ]
    report = ComplianceReportGenerator(tmp_path).generate_report(
        ComplianceFramework.SOC2, START, END, records
    )
    assert report["summary"]["pass_rate"] == 0.5
    assert datetime.fromisoformat(report["period"]["start"]) == START
    assert datetime.fromisoformat(report["period"]["end"]) == END
    with Path(report["pdf_export_path"]).open("rb") as stream:
        pages = [page.extract_text() for page in PdfReader(stream, strict=True).pages]
    assert len(pages) > 1
    for page in pages:
        assert f"Period start {report['period']['start']}" in page
        assert f"Period end {report['period']['end']}" in page
    assert f"Executed {first}" in pages[0]
    assert f"Executed {first}" in pages[1] and "record continued" in pages[1]
    assert f"Executed {last}" in pages[-1]


def test_empty_observation_span_marks_generation_only(tmp_path):
    report = ComplianceReportGenerator(tmp_path).generate_report(
        ComplianceFramework.SOC2, None, None, []
    )
    assert report["period"] == {
        "start": report["generated_at"],
        "end": report["generated_at"],
    }
    assert report["summary"]["overall_result"] == "not_measured"


def test_pdf_route_derives_span_from_unordered_precise_offsets(
    tmp_path, authenticated_client, monkeypatch
):
    from backend.reports.compliance import compliance_reporter

    monkeypatch.setattr(compliance_reporter, "output_dir", tmp_path)
    # The same local clock reading occurs twice when daylight saving ends.
    first = "2026-11-01T01:30:00.123456-07:00"
    last = "2026-11-01T01:30:00.123456-08:00"
    middle = "2026-11-01T09:00:00+00:00"
    records = [
        {**_record(1, "passed"), "executed_at": last},
        {**_record(2, "failed"), "executed_at": first},
        {**_record(3, "passed"), "executed_at": middle},
    ]
    path = "/api/v1/compliance/report/pdf"
    with authenticated_client.post(path, json={"data_points": records}) as response:
        assert response.status_code == 200
        assert response.mimetype == "application/pdf"
        with BytesIO(response.get_data()) as stream:
            text = PdfReader(stream, strict=True).pages[0].extract_text()
    assert f"Period start {first}" in text
    assert f"Period end {last}" in text
    assert "not an independent audit, attestation, or certification" in text
    for record in records:
        assert f"Executed {record['executed_at']}" in text
        assert record["source_record"] not in text


def test_pdf_route_rejects_missing_time_zone(
    tmp_path, authenticated_client, monkeypatch
):
    from backend.reports.compliance import compliance_reporter

    monkeypatch.setattr(compliance_reporter, "output_dir", tmp_path)
    naive = {**_record(1, "passed"), "executed_at": "2026-11-01T01:30:00"}
    with authenticated_client.post(
        "/api/v1/compliance/report/pdf", json={"data_points": [naive]}
    ) as response:
        assert response.status_code == 422
    assert not list(tmp_path.iterdir())
