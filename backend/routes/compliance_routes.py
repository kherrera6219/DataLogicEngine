"""
UKG Compliance Standards API

This module provides API endpoints for managing and accessing compliance standards
in the Universal Knowledge Graph (UKG) system.
"""

from datetime import UTC, datetime, timedelta
from flask import Blueprint, request, jsonify, current_app

from backend.auth.api_decorators import api_login_required, api_admin_required
from backend.axis_runtime import ensure_compliance_catalogues
from backend.schemas.api_request_schemas import (
    ComplianceReportRequest,
    ComplianceStandardCreateRequest,
    RegulatoryComplianceMapRequest,
)
from backend.utils.error_normalization import normalize_public_error_message
from backend.utils.flask_request_validation import (
    get_validated_payload,
    validate_json_payload,
)

compliance_bp = Blueprint("compliance_api", __name__, url_prefix="/api/v1/compliance")


def _get_compliance_manager():
    """Return compliance manager (axis 7) or None if not yet initialised."""
    axis_system = current_app.config.get("AXIS_SYSTEM")
    if not axis_system or not hasattr(axis_system, "axis_managers"):
        return None
    return axis_system.axis_managers.get(7)


def _compliance_unavailable():
    """Standard 503 response when the compliance manager has not initialised.

    Logged at WARNING so an operator can see from app.log why the Compliance
    page has no standards; the 503 used to leave no trace there.
    """
    current_app.logger.warning(
        "Compliance standards request refused (503): the axis-7 compliance manager "
        "is not initialised (app.config['AXIS_SYSTEM'] has no axis 7). path=%s",
        request.path,
    )
    return jsonify(
        {
            "status": "error",
            "message": "Compliance manager not yet initialized",
            "timestamp": datetime.now().isoformat(),
        }
    ), 503


@compliance_bp.route("/standards", methods=["GET"])
@api_login_required
def get_compliance_standards():
    """Get all compliance standards or filtered by type."""
    try:
        standard_type = request.args.get("type")

        compliance_manager = _get_compliance_manager()
        if not compliance_manager:
            return _compliance_unavailable()

        # The app's own registry starts with the public NIST catalogues.
        ensure_compliance_catalogues(current_app._get_current_object())
        result = compliance_manager.get_compliance_hierarchy(standard_type)
        if isinstance(result, dict) and result.get("status") == "error":
            # The manager reports failures in-band; do not send them as 200 OK.
            current_app.logger.error(
                "Compliance hierarchy failed: %s", result.get("message")
            )
            return jsonify(result), 500

        return jsonify(result)

    except Exception as e:
        current_app.logger.error(f"Error getting compliance standards: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error getting compliance standards"
                ),
                "timestamp": datetime.now().isoformat(),
            }
        ), 500


@compliance_bp.route("/standards", methods=["POST"])
@api_admin_required
@validate_json_payload(ComplianceStandardCreateRequest)
def create_compliance_standard():
    """Create a new compliance standard."""
    try:
        payload = get_validated_payload(ComplianceStandardCreateRequest)
        if payload is None:
            return jsonify(
                {
                    "status": "error",
                    "message": "Invalid request payload",
                    "timestamp": datetime.now().isoformat(),
                }
            ), 422

        data = payload.model_dump()
        parent_id = data.pop("parent_id", None)

        compliance_manager = _get_compliance_manager()
        if not compliance_manager:
            return _compliance_unavailable()

        result = compliance_manager.register_compliance_standard(data, parent_id)

        if result.get("status") == "error":
            return jsonify(result), 400

        return jsonify(result), 201

    except Exception as e:
        current_app.logger.error(f"Error creating compliance standard: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error creating compliance standard"
                ),
                "timestamp": datetime.now().isoformat(),
            }
        ), 500


@compliance_bp.route("/standards/<standard_id>", methods=["GET"])
@api_login_required
def get_compliance_standard(standard_id):
    """Get a specific compliance standard by ID."""
    try:
        db_manager = current_app.config.get("DB_MANAGER")

        if not db_manager:
            return jsonify(
                {
                    "status": "error",
                    "message": "Database manager not initialized",
                    "timestamp": datetime.now().isoformat(),
                }
            ), 500

        standards = db_manager.get_nodes_by_properties(
            {"id": standard_id, "node_type": "compliance_standard"}
        )

        if not standards:
            return jsonify(
                {
                    "status": "error",
                    "message": f"Compliance standard not found: {standard_id}",
                    "timestamp": datetime.now().isoformat(),
                }
            ), 404

        standard = standards[0]

        # Get parent standard if it exists
        parent_edge = None
        parent_standard = None

        incoming_edges = db_manager.get_incoming_edges(
            standard["uid"], ["has_standard"]
        )
        if incoming_edges:
            parent_edge = incoming_edges[0]
            parent_uid = parent_edge["source_id"]
            parent_standard = db_manager.get_node(parent_uid)

        # Get child standards
        child_standards = []
        outgoing_edges = db_manager.get_outgoing_edges(
            standard["uid"], ["has_standard"]
        )

        for edge in outgoing_edges:
            child_uid = edge["target_id"]
            child_node = db_manager.get_node(child_uid)

            if child_node:
                child_standards.append({"standard": child_node, "edge": edge})

        return jsonify(
            {
                "status": "success",
                "standard": standard,
                "parent": parent_standard,
                "parent_edge": parent_edge,
                "child_standards": child_standards,
                "child_count": len(child_standards),
                "timestamp": datetime.now().isoformat(),
            }
        )

    except Exception as e:
        current_app.logger.error(f"Error getting compliance standard: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error getting compliance standard"
                ),
                "timestamp": datetime.now().isoformat(),
            }
        ), 500


@compliance_bp.route("/sector/<sector_id>", methods=["GET"])
@api_login_required
def get_sector_compliance(sector_id):
    """Get compliance standards for a sector."""
    try:
        standard_type = request.args.get("type")

        compliance_manager = _get_compliance_manager()
        if not compliance_manager:
            return _compliance_unavailable()

        result = compliance_manager.find_compliance_for_sector(sector_id, standard_type)

        return jsonify(result)

    except Exception as e:
        current_app.logger.error(f"Error getting sector compliance: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error getting sector compliance"
                ),
                "timestamp": datetime.now().isoformat(),
            }
        ), 500


@compliance_bp.route("/map-regulatory", methods=["POST"])
@api_admin_required
@validate_json_payload(RegulatoryComplianceMapRequest)
def map_regulatory_to_compliance():
    """Map a regulatory framework to a compliance standard."""
    try:
        payload = get_validated_payload(RegulatoryComplianceMapRequest)
        if payload is None:
            return jsonify(
                {
                    "status": "error",
                    "message": "Invalid request payload",
                    "timestamp": datetime.now().isoformat(),
                }
            ), 422

        regulatory_uid = payload.regulatory_uid
        compliance_uid = payload.compliance_uid
        relationship_type = payload.relationship_type
        confidence = payload.confidence

        compliance_manager = _get_compliance_manager()
        if not compliance_manager:
            return _compliance_unavailable()

        result = compliance_manager.map_regulatory_to_compliance(
            regulatory_uid, compliance_uid, relationship_type, confidence
        )

        if result.get("status") == "error":
            return jsonify(result), 400

        return jsonify(result), 201

    except Exception as e:
        current_app.logger.error(f"Error mapping regulatory to compliance: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error mapping regulatory to compliance"
                ),
                "timestamp": datetime.now().isoformat(),
            }
        ), 500


@compliance_bp.route("/audit/export", methods=["GET"])
@api_admin_required
def export_audit_logs_route():
    """Export audit logs to CSV."""
    from io import BytesIO
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from flask import send_file
    from backend.security.audit_logger import AuditExportLimitExceeded
    from extensions import audit_logger

    try:
        days = request.args.get("days", 30, type=int)
        end_time = datetime.now(UTC)
        start_time = end_time - timedelta(days=days)
        filename = f"audit_export_{end_time:%Y%m%d%H%M%S}.csv"

        # Isolate simultaneous exports and release the file before responding,
        # including on Windows where an open download would prevent removal.
        with TemporaryDirectory(dir=audit_logger.log_dir) as directory:
            filepath = Path(directory) / filename
            count = audit_logger.export_to_csv(
                str(filepath), start_time=start_time, end_time=end_time
            )
            if count == 0:
                return jsonify(
                    {
                        "status": "success",
                        "message": "No logs found for the specified period",
                        "count": 0,
                    }
                )
            content = filepath.read_bytes()

        return send_file(BytesIO(content), as_attachment=True, download_name=filename)

    except AuditExportLimitExceeded:
        return jsonify(
            {"status": "error", "message": AuditExportLimitExceeded.public_message}
        ), 422
    except Exception as e:
        current_app.logger.error(f"Error exporting audit logs: {str(e)}")
        return jsonify(
            {
                "status": "error",
                "message": normalize_public_error_message(
                    str(e), "Error exporting logs"
                ),
            }
        ), 500


@compliance_bp.route("/report/pdf", methods=["POST"])
@api_login_required
@validate_json_payload(ComplianceReportRequest)
def export_compliance_report():
    """Generate a non-certifying self-assessment evidence PDF."""
    from backend.reports.compliance import compliance_reporter, ComplianceFramework
    from flask import send_file
    import os

    try:
        payload = get_validated_payload(ComplianceReportRequest)
        if payload is None:
            return jsonify({"error": "Invalid request payload"}), 422

        framework_val = payload.framework
        framework = ComplianceFramework(framework_val)

        report = compliance_reporter.generate_report(
            framework=framework,
            start_date=None,
            end_date=None,
            data_points=payload.data_points,
        )

        pdf_path = report.get("pdf_export_path")
        if pdf_path and os.path.exists(pdf_path):
            return send_file(pdf_path, as_attachment=True)
        else:
            return jsonify({"error": "Failed to generate PDF"}), 500

    except Exception as e:
        current_app.logger.error(f"Compliance report generation failed: {e}")
        return jsonify(
            {
                "error": normalize_public_error_message(
                    str(e), "Compliance report generation failed"
                )
            }
        ), 500
