"""
Knowledge Routes Blueprint

Handles CRUD operations for Core Knowledge Entities:
- Pillar Levels (Axis 1)
- Sectors (Axis 2)
- Domains (Axis 3)
- Knowledge Nodes (Axis 5)
"""

import uuid
import logging
from flask import Blueprint
from extensions import db
from models import PillarLevel, Sector, Domain, KnowledgeNode
from backend.auth.api_decorators import api_login_required, api_admin_required
from backend.schemas.api_request_schemas import (
    DomainCreateRequest,
    KnowledgeNodeCreateRequest,
    PillarLevelCreateRequest,
    SectorCreateRequest,
)
from backend.utils.error_normalization import normalize_public_error_message
from backend.utils.flask_request_validation import (
    get_validated_payload,
    validate_json_payload,
)
from backend.utils.responses import error_response, success_response

# Namespaced under /api/v1/knowledge/* so sectors/domains do not collide with
# ukg_api routes mounted at /api/v1 (Phase 2 uniqueness).
knowledge_bp = Blueprint("knowledge_api", __name__, url_prefix="/api/v1/knowledge")
logger = logging.getLogger(__name__)

# --- PILLAR LEVELS ---


@knowledge_bp.route("/pillar-levels", methods=["GET"])
@api_login_required
def get_pillar_levels():
    """Get all pillar levels."""
    pillar_levels = PillarLevel.query.all()
    return success_response([p.to_dict() for p in pillar_levels])


@knowledge_bp.route("/pillar-levels/<pillar_id>", methods=["GET"])
@api_login_required
def get_pillar_level(pillar_id):
    """Get a specific pillar level."""
    pillar_level = PillarLevel.query.filter_by(pillar_id=pillar_id).first()
    if not pillar_level:
        return error_response(f"Pillar level with ID {pillar_id} not found", 404)
    return success_response(pillar_level.to_dict())


@knowledge_bp.route("/pillar-levels", methods=["POST"])
@api_admin_required
@validate_json_payload(PillarLevelCreateRequest)
def create_pillar_level():
    """Create a new pillar level."""
    payload = get_validated_payload(PillarLevelCreateRequest)
    if payload is None:
        return error_response("Invalid request payload", 422)

    existing = PillarLevel.query.filter_by(pillar_id=payload.pillar_id).first()
    if existing:
        return error_response(
            f"Pillar level with ID {payload.pillar_id} already exists", 409
        )

    new_pillar = PillarLevel(
        uid=str(uuid.uuid4()),
        pillar_id=payload.pillar_id,
        name=payload.name,
        description=payload.description,
        sublevels=payload.sublevels,
    )

    db.session.add(new_pillar)
    try:
        db.session.commit()
        return success_response(
            new_pillar.to_dict(), "Pillar level created successfully", 201
        )
    except Exception as e:
        db.session.rollback()
        return error_response(
            normalize_public_error_message(str(e), "Failed to create pillar level"), 500
        )


# --- SECTORS ---


@knowledge_bp.route("/sectors", methods=["GET"])
@api_login_required
def get_sectors():
    sectors = Sector.query.all()
    return success_response([s.to_dict() for s in sectors])


@knowledge_bp.route("/sectors/<sector_code>", methods=["GET"])
@api_login_required
def get_sector(sector_code):
    sector = Sector.query.filter_by(sector_code=sector_code).first()
    if not sector:
        return error_response(f"Sector with code {sector_code} not found", 404)
    return success_response(sector.to_dict())


@knowledge_bp.route("/sectors", methods=["POST"])
@api_admin_required
@validate_json_payload(SectorCreateRequest)
def create_sector():
    payload = get_validated_payload(SectorCreateRequest)
    if payload is None:
        return error_response("Invalid request payload", 422)

    existing = Sector.query.filter_by(sector_code=payload.sector_code).first()
    if existing:
        return error_response(
            f"Sector with code {payload.sector_code} already exists", 409
        )

    new_sector = Sector(
        uid=str(uuid.uuid4()),
        sector_code=payload.sector_code,
        name=payload.name,
        description=payload.description,
        parent_sector_id=payload.parent_sector_id,
    )

    db.session.add(new_sector)
    try:
        db.session.commit()
        return success_response(
            new_sector.to_dict(), "Sector created successfully", 201
        )
    except Exception as e:
        db.session.rollback()
        return error_response(
            normalize_public_error_message(str(e), "Failed to create sector"), 500
        )


# --- DOMAINS ---


@knowledge_bp.route("/domains", methods=["GET"])
@api_login_required
def get_domains():
    domains = Domain.query.all()
    return success_response([d.to_dict() for d in domains])


@knowledge_bp.route("/domains/<domain_code>", methods=["GET"])
@api_login_required
def get_domain(domain_code):
    domain = Domain.query.filter_by(domain_code=domain_code).first()
    if not domain:
        return error_response(f"Domain with code {domain_code} not found", 404)
    return success_response(domain.to_dict())


@knowledge_bp.route("/domains", methods=["POST"])
@api_admin_required
@validate_json_payload(DomainCreateRequest)
def create_domain():
    payload = get_validated_payload(DomainCreateRequest)
    if payload is None:
        return error_response("Invalid request payload", 422)

    existing = Domain.query.filter_by(domain_code=payload.domain_code).first()
    if existing:
        return error_response(
            f"Domain with code {payload.domain_code} already exists", 409
        )

    new_domain = Domain(
        uid=str(uuid.uuid4()),
        domain_code=payload.domain_code,
        name=payload.name,
        description=payload.description,
        sector_id=payload.sector_id,
        parent_domain_id=payload.parent_domain_id,
    )

    db.session.add(new_domain)
    try:
        db.session.commit()
        return success_response(
            new_domain.to_dict(), "Domain created successfully", 201
        )
    except Exception as e:
        db.session.rollback()
        return error_response(
            normalize_public_error_message(str(e), "Failed to create domain"), 500
        )


# --- KNOWLEDGE NODES ---


@knowledge_bp.route("/knowledge-nodes", methods=["GET"])
@api_login_required
def get_knowledge_nodes():
    nodes = KnowledgeNode.query.all()
    return success_response([n.to_dict() for n in nodes])


@knowledge_bp.route("/knowledge-nodes/<uid>", methods=["GET"])
@api_login_required
def get_knowledge_node(uid):
    node = KnowledgeNode.query.filter_by(uid=uid).first()
    if not node:
        return error_response(f"Node {uid} not found", 404)
    return success_response(node.to_dict())


@knowledge_bp.route("/knowledge-nodes", methods=["POST"])
@api_admin_required
@validate_json_payload(KnowledgeNodeCreateRequest)
def create_knowledge_node():
    payload = get_validated_payload(KnowledgeNodeCreateRequest)
    if payload is None:
        return error_response("Invalid request payload", 422)

    new_node = KnowledgeNode(
        uid=str(uuid.uuid4()),
        title=payload.title,
        content=payload.content,
        content_type=payload.content_type,
        pillar_level_id=payload.pillar_level_id,
        domain_id=payload.domain_id,
        location_id=payload.location_id,
        metadata=payload.metadata,
    )

    db.session.add(new_node)
    try:
        db.session.commit()
        return success_response(new_node.to_dict(), "Node created successfully", 201)
    except Exception as e:
        db.session.rollback()
        return error_response(
            normalize_public_error_message(str(e), "Failed to create node"), 500
        )
