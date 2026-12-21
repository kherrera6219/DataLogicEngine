"""
Context Experts API (Axis 11).

These routes were wired before any context-expert store existed: ``AxisSystem``
has never exposed ``axis11``, so every handler raised and answered 500 to any
caller, signed in or not. Until the capability is built, the routes require an
authenticated caller and answer an explicit 501 instead of crashing, so a client
can tell "not available" from "failed", and an anonymous caller is refused.
"""

from __future__ import annotations

from flask import Blueprint, jsonify

from backend.auth.api_decorators import api_login_required

contextual_bp = Blueprint("contextual", __name__, url_prefix="/api/contextual")

NOT_IMPLEMENTED_CODE = "CONTEXT_EXPERTS_NOT_IMPLEMENTED"


@contextual_bp.before_request
@api_login_required
def require_authenticated_caller():
    """Refuse anonymous callers before any handler runs."""
    return None


def _not_implemented():
    return jsonify(
        {
            "success": False,
            "error": "Context experts are not available in this version",
            "code": NOT_IMPLEMENTED_CODE,
        }
    ), 501


@contextual_bp.route("/experts", methods=["GET"])
def get_all_experts():
    return _not_implemented()


@contextual_bp.route("/experts/<expert_id>", methods=["GET"])
def get_expert(expert_id):
    return _not_implemented()


@contextual_bp.route("/expertise-model/<expert_id>", methods=["GET"])
def get_expertise_model(expert_id):
    return _not_implemented()


@contextual_bp.route("/by-sector/<sector_id>", methods=["GET"])
def get_experts_by_sector(sector_id):
    return _not_implemented()


@contextual_bp.route("/branch-structure", methods=["GET"])
def get_branch_structure():
    return _not_implemented()
