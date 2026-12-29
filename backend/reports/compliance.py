"""Compliance control-map self-assessment evidence reports."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from backend.compliance.evidence import (
    ComplianceEvidenceError,
    normalize_evidence_record,
    summarize_evidence,
)
from backend.reports.pdf_evidence import write_evidence_pdf

logger = logging.getLogger(__name__)


class ComplianceFramework(Enum):
    """Framework maps supported for self-assessment evidence organization."""

    SOC2 = "SOC2"
    GDPR = "GDPR"
    HIPAA = "HIPAA"
    ISO27001 = "ISO27001"
    CCPA = "CCPA"


class ComplianceReportGenerator:
    """Generate non-certifying reports from supplied, versioned evidence records."""

    def __init__(self, output_dir: str = "reports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_report(
        self,
        framework: ComplianceFramework,
        start_date: datetime | None,
        end_date: datetime | None,
        data_points: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Check an inclusive interval, or derive the observed span if both bounds are absent."""
        records = [normalize_evidence_record(item) for item in data_points]
        executions = [
            datetime.fromisoformat(record["executed_at"]) for record in records
        ]
        generated_at = datetime.now().astimezone()
        if start_date is None and end_date is None:
            # An empty export has no observations and only the generation instant.
            start = min(executions, default=generated_at)
            end = max(executions, default=generated_at)
        else:
            if start_date is None or end_date is None:
                raise ValueError("compliance_report_period_invalid")
            start, end = start_date.astimezone(), end_date.astimezone()
            if end < start:
                raise ValueError("compliance_report_period_invalid")
            if any(not start <= instant <= end for instant in executions):
                raise ComplianceEvidenceError("compliance_evidence_outside_period")
        report = {
            "schema_version": "dle.compliance-evidence-report.v1",
            "report_id": f"RPT-{uuid.uuid4()}",
            "report_classification": "self_assessment_evidence",
            "framework_map": framework.value,
            "framework_map_is_certification": False,
            "generated_at": generated_at.isoformat(),
            "period": {
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
            "summary": summarize_evidence(records),
            "evidence_records": records,
            "limitations": [
                "This report is application-generated self-assessment evidence.",
                "It is not an independent audit, attestation, or certification.",
                "Organizational and process controls outside recorded checks are not assessed.",
            ],
        }
        report["pdf_export_path"] = self.export_to_pdf(report)
        return report

    def export_to_pdf(self, report: dict[str, Any]) -> str:
        framework = str(report["framework_map"])
        filename = f"{report['report_id']}_{framework}_SELF_ASSESSMENT.pdf"
        filepath = self.output_dir / filename
        temporary = filepath.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as stream:
                write_evidence_pdf(report, stream)
            temporary.replace(filepath)
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            raise RuntimeError("compliance_evidence_pdf_export_failed") from exc
        logger.info(
            "Compliance self-assessment evidence report exported",
            extra={
                "event": "compliance_evidence_report.exported",
                "report_id": report["report_id"],
                "framework_map": framework,
                "record_count": report["summary"]["record_count"],
            },
        )
        return os.fspath(filepath)


compliance_reporter = ComplianceReportGenerator()
