#!/usr/bin/env python3
"""
INTERNAL / UNQUALIFIED DIAGNOSTIC HELPER — NOT A SOC 2 REPORT.

DataLogicEngine is installed software, not a hosted service organization;
SOC 2 Type I / II attestations do not apply (see
``docs/compliance/STANDARDS_BLUEPRINT.md``).

This legacy helper wraps local ``SOC2ComplianceManager`` self-assessment
events into a diagnostic JSON file. It does NOT produce an audit, attestation,
management assertion, or compliance percentage (no simulated ``90%`` or
``66.67%`` effectiveness scores).
"""

import os
import sys
import json
import logging
import argparse
from datetime import UTC, datetime, timedelta

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("soc2_report_generator.log"),
    ],
)

logger = logging.getLogger(__name__)


def setup_folders():
    """Create necessary folders for the report generator."""
    folders = ["reports/soc2", "reports/soc2/evidence"]
    for folder in folders:
        if not os.path.exists(folder):
            os.makedirs(folder)
            logger.info(f"Created folder: {folder}")


def get_compliance_manager():
    """Get the ComplianceManager instance."""
    from backend.security import get_compliance_manager

    return get_compliance_manager()


def get_security_manager():
    """Get the SecurityManager instance."""
    from backend.security import get_security_manager

    return get_security_manager()


def get_audit_logger():
    """Get the AuditLogger instance."""
    from backend.security import get_audit_logger

    return get_audit_logger()


def generate_report(
    start_date=None, end_date=None, report_type="SOC2-Type2", output_format="json"
):
    """
    Generate a SOC 2 compliance report.

    Args:
        start_date: Start date for the report period
        end_date: End date for the report period
        report_type: Type of report to generate
        output_format: Format for the report output

    Returns:
        Path to the generated report
    """
    logger.warning(
        "Running internal unqualified diagnostic helper (NOT a SOC 2 audit, "
        "attestation, or compliance percentage)."
    )

    # Set default dates if not provided
    if end_date is None:
        end_date = datetime.now(UTC)

    if start_date is None:
        # Default to 6 months for diagnostic window
        start_date = end_date - timedelta(days=180)

    # Get the compliance manager
    compliance_manager = get_compliance_manager()

    # Generate the compliance report
    report = compliance_manager.generate_compliance_report(
        start_date=start_date, end_date=end_date
    )

    # Explicitly mark output as an internal unqualified diagnostic artifact
    report["report_classification"] = "internal_unqualified_diagnostic_stub"
    report["is_soc2_report"] = False
    report["certification_claim"] = False
    report["independent_assessment"] = False
    report["notice"] = (
        "Internal unqualified diagnostic helper only. Contains no simulated "
        "compliance percentage, audit opinion, or management assertion."
    )
    report["report_type"] = report_type
    report["organization"] = "DataLogicEngine (installed software)"
    report["scope"] = {
        "services_included": (
            "Local self-assessment diagnostic events only; NOT a hosted SOC 2 service scope"
        ),
        "locations": "Customer-controlled workstation, server, or VM",
        "system_components": [
            "Local API listener (loopback default)",
            "Desktop authentication services",
            "Data processing engine",
            "Local app-owned data stores",
            "User interface components",
        ],
    }

    # Control assessment summary (no fabricated effectiveness percentages)
    report["control_assessment"] = {
        "security": assess_controls("security"),
        "availability": assess_controls("availability"),
        "processing_integrity": assess_controls("processing_integrity"),
        "confidentiality": assess_controls("confidentiality"),
        "privacy": assess_controls("privacy"),
    }

    # No fabricated security incidents or system change approvals
    report["security_incidents"] = get_security_incidents(start_date, end_date)
    report["system_changes"] = get_system_changes(start_date, end_date)

    # No management assertion emitted by an automated diagnostic script
    report["management_assertion"] = None
    report["management_assertion_status"] = "not_applicable_unqualified_helper"

    # Generate report file
    report_id = report["report_id"]
    period_start = start_date.strftime("%Y%m%d")
    period_end = end_date.strftime("%Y%m%d")

    report_filename = f"reports/soc2/UKG_SOC2_{report_type}_{period_start}_to_{period_end}_{report_id}.json"

    with open(report_filename, "w") as f:
        json.dump(report, f, indent=2)

    logger.info(f"SOC 2 report generated: {report_filename}")

    # Generate report in other formats if requested
    if output_format.lower() == "pdf":
        # In a real implementation, this would generate a PDF report
        # For now, we'll just create a dummy PDF file
        pdf_filename = report_filename.replace(".json", ".pdf")
        with open(pdf_filename, "w") as f:
            f.write(
                f"SOC 2 Report PDF would be generated here. See {report_filename} for the actual report data."
            )

        logger.info(f"PDF report placeholder created: {pdf_filename}")
        return pdf_filename

    return report_filename


def assess_controls(category):
    """
    Return an honest unmeasured placeholder for a control category.

    Simulated effectiveness percentages (e.g. ``90%`` / ``66.67%``) are
    intentionally disabled: this script is an internal unqualified diagnostic
    helper, not a SOC 2 assessment.
    """
    control_counts = {
        "security": 15,
        "availability": 12,
        "processing_integrity": 10,
        "confidentiality": 8,
        "privacy": 7,
    }
    total_controls = control_counts.get(category, 0)
    return {
        "status": "not_measured",
        "total_controls": total_controls,
        "effective": None,
        "ineffective": None,
        "not_tested": total_controls,
        "effectiveness_percentage": None,
        "notable_findings": [],
        "note": (
            "Internal unqualified diagnostic helper only; simulated compliance "
            "percentages have been removed."
        ),
    }


def get_security_incidents(start_date, end_date):
    """Return an empty list; fabricated incident records are prohibited."""
    return []


def get_system_changes(start_date, end_date):
    """Return an empty list; fabricated change-approval records are prohibited."""
    return []


def parse_args():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Internal unqualified diagnostic helper for local control-map events "
            "(NOT a SOC 2 audit or certification report)."
        )
    )

    parser.add_argument(
        "--start-date",
        help="Start date for the report period (YYYY-MM-DD)",
        type=lambda d: datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=UTC),
    )

    parser.add_argument(
        "--end-date",
        help="End date for the report period (YYYY-MM-DD)",
        type=lambda d: datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=UTC),
    )

    parser.add_argument(
        "--report-type",
        help="Type of report to generate",
        choices=["SOC2-Type1", "SOC2-Type2"],
        default="SOC2-Type2",
    )

    parser.add_argument(
        "--output-format",
        help="Format for the report output",
        choices=["json", "pdf"],
        default="json",
    )

    return parser.parse_args()


def main():
    """Main entry point for the report generator."""
    # Parse command line arguments
    args = parse_args()

    # Set up folders
    setup_folders()

    # Generate the report
    report_file = generate_report(
        start_date=args.start_date,
        end_date=args.end_date,
        report_type=args.report_type,
        output_format=args.output_format,
    )

    print(f"SOC 2 report generated: {report_file}")


if __name__ == "__main__":
    main()
