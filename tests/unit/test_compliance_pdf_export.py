"""Read back real compliance reports without relying on desktop PDF software."""

from datetime import UTC, datetime
from pathlib import Path
from typing import IO

import pytest
from pypdf import PdfReader, PdfWriter

from backend.reports.compliance import ComplianceFramework, ComplianceReportGenerator


_NOW = datetime(2026, 12, 27, tzinfo=UTC)


def _record(control: str, reference: str, result: str = "passed") -> dict[str, str]:
    return {
        "control_id": control,
        "claim_type": "automated_control_check",
        "check_version": "test.v1",
        "executed_at": _NOW.isoformat(),
        "scope": "local_application_runtime",
        "result": result,
        "evidence_ref": reference,
        "source_record": "internal-record",
    }


def _pages(directory: Path, records: list[dict[str, str]]) -> list[str]:
    report = ComplianceReportGenerator(str(directory)).generate_report(
        ComplianceFramework.ISO27001, _NOW, _NOW, records
    )
    path = Path(report["pdf_export_path"])
    assert path == directory / f"{report['report_id']}_ISO27001_SELF_ASSESSMENT.pdf"
    with path.open("rb") as stream:
        pages = PdfReader(stream, strict=True).pages
        text = [page.extract_text() for page in pages]
    for index, content in enumerate(text, start=1):
        assert f"Page {index}" in content
        assert report["report_id"] in content
        assert report["generated_at"] in content
        assert "ISO27001 Control-Map Self-Assessment Evidence" in content
        assert "not an independent audit, attestation, or certification" in content
        assert "Control Claim type Result Evidence reference" in content
    return text


def test_empty_pdf_does_not_report_a_successful_check(tmp_path: Path):
    (text,) = _pages(tmp_path, [])
    assert "No evidence supplied" in text
    assert "Overall check result not_measured" in text
    assert "Pass rate Not measured" in text


def test_multipage_pdf_preserves_records_in_order_and_repeats_headers(tmp_path: Path):
    records = [
        _record(f"CTRL-{i:03}", f"file-{i:03}.json", "passed" if i % 2 else "failed")
        for i in range(70)
    ]
    pages = _pages(tmp_path, records)
    assert len(pages) >= 3
    assert "Overall check result checks_failed" in pages[0]
    assert "Pass rate 50.0%" in pages[0]
    assert "Measured checks 70" in pages[0]
    assert "Passed checks 35" in pages[0]
    assert [
        line for page in pages for line in page.splitlines() if line.startswith("CTRL-")
    ] == [
        f"{r['control_id']} {r['claim_type']} {r['result']} {r['evidence_ref']}"
        for r in records
    ]
    assert "internal-record" not in "".join(pages)


def test_pdf_treats_punctuation_and_control_characters_as_data(tmp_path: Path):
    reference = r") Tj ET BT (\<café> £ €" + "\nπ"
    (text,) = _pages(tmp_path, [_record("A1", reference)])
    assert r") Tj ET BT (\<café> £ €\n\u03c0" in text


def test_pdf_continues_a_maximum_length_row_without_losing_data(tmp_path: Path):
    pages = _pages(tmp_path, [_record("A" * 512, "日" * 512)])
    assert len(pages) > 1
    assert "record continued" in pages[1]
    body = "".join(p.split("Evidence reference\n", 1)[1] for p in pages)
    assert body.count("A") == 512
    assert body.count(r"\u65e5") == 512


def test_interrupted_export_never_publishes_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def interrupt(_writer: PdfWriter, stream: IO[bytes]) -> None:
        stream.write(b"%PDF-partial")
        raise OSError("incomplete write")

    monkeypatch.setattr(PdfWriter, "write", interrupt)
    with pytest.raises(RuntimeError, match="compliance_evidence_pdf_export_failed"):
        _pages(tmp_path, [])
    assert not list(tmp_path.iterdir())
