"""
GDPR Compliance Tools for DataLogicEngine

Provides endpoints for:
- Data export (user data portability). Implemented.
- Data deletion, consent management and access requests. Not implemented:
  these answer 501 rather than claiming a request was recorded.
"""

import logging
import json
import io
from datetime import datetime, UTC
from flask import Blueprint, jsonify, send_file
from flask_login import current_user
from backend.auth.api_decorators import api_session_login_required
from extensions import db
from models import ChatSession as Chat, ChatMessage as Message, KnowledgeGraphNode

logger = logging.getLogger(__name__)

gdpr_bp = Blueprint("gdpr", __name__, url_prefix="/api/v1/gdpr")


@gdpr_bp.route("/export", methods=["POST"])
@api_session_login_required
def export_user_data():
    """
    Export all user data (GDPR Article 20 - Data Portability).

    Returns:
        JSON file containing the profile, chat sessions and available knowledge metadata
    """
    try:
        user_id = current_user.id

        # Collect user profile data
        user_data = {
            "export_date": datetime.now(UTC).isoformat(),
            "export_type": "gdpr_data_portability",
            "user_profile": {
                "id": current_user.id,
                "username": current_user.username,
                "email": current_user.email,
                "created_at": str(getattr(current_user, "created_at", None)),
            },
            "chat_sessions": [],
            "knowledge_nodes": [],
            "preferences": {},
            "consent_records": [],
        }

        # Collect chat sessions. A failure here fails the whole export: a
        # file that silently omits sections would read as a complete export.
        sessions = db.session.query(Chat).filter_by(user_id=user_id).all()
        for session in sessions:
            session_data = {
                "id": str(session.id),
                "created_at": str(session.created_at),
                "messages": [],
            }
            # Get messages if available
            if hasattr(Message, "session_id"):
                messages = (
                    db.session.query(Message).filter_by(session_id=session.id).all()
                )
                session_data["messages"] = [
                    {
                        "role": m.role,
                        "content": m.content,
                        "created_at": str(m.created_at),
                    }
                    for m in messages
                ]
            user_data["chat_sessions"].append(session_data)

        # Collect knowledge nodes created by user
        tenant_id = getattr(current_user, "tenant_id", None)
        if tenant_id:
            nodes = (
                db.session.query(KnowledgeGraphNode)
                .filter_by(tenant_id=tenant_id)
                .all()
            )
        else:
            nodes = []
        user_data["knowledge_nodes"] = [
            {"uid": n.node_id, "name": n.label, "created_at": str(n.created_at)}
            for n in nodes
        ]

        # Create JSON file
        export_json = json.dumps(user_data, indent=2)
        buffer = io.BytesIO(export_json.encode("utf-8"))
        buffer.seek(0)

        return send_file(
            buffer,
            mimetype="application/json",
            as_attachment=True,
            download_name=f"user_data_export_{datetime.now(UTC).strftime('%Y%m%d')}.json",
        )

    except Exception:
        logger.exception("Data export failed; no partial export was returned")
        return jsonify(
            {
                "success": False,
                "error": "Failed to export user data",
                "code": "DATA_EXPORT_FAILED",
            }
        ), 500


# Deletion requests, consent records and access requests have no storage or
# processing behind them. These routes used to answer success with invented
# request ids, grace periods and consent values while storing nothing. Until
# the capability exists they answer an explicit 501, so no caller is told that
# a request was recorded or that data will be deleted.
NOT_IMPLEMENTED_CODE = "DATA_RIGHTS_REQUEST_NOT_IMPLEMENTED"


def _not_implemented(capability: str):
    return jsonify(
        {
            "success": False,
            "error": f"{capability} is not available in this version",
            "code": NOT_IMPLEMENTED_CODE,
        }
    ), 501


@gdpr_bp.route("/delete", methods=["POST"])
@api_session_login_required
def request_data_deletion():
    """Data deletion requests are not implemented; nothing is recorded."""
    return _not_implemented("Data deletion requests")


@gdpr_bp.route("/consent", methods=["GET"])
@api_session_login_required
def get_consent_status():
    """Consent preferences are not stored; none are reported."""
    return _not_implemented("Consent preferences")


@gdpr_bp.route("/consent", methods=["POST"])
@api_session_login_required
def update_consent():
    """Consent preferences are not stored; nothing is saved."""
    return _not_implemented("Consent preferences")


@gdpr_bp.route("/access-request", methods=["POST"])
@api_session_login_required
def submit_access_request():
    """Access requests are not implemented; use /export for a data copy."""
    return _not_implemented("Data access requests")
