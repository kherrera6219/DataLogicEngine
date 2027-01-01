import json
import logging
import os
import uuid

import graphene
from flask import (
    Blueprint,
    current_app,
    has_app_context,
    has_request_context,
    jsonify,
    request,
)
from flask_login import current_user
from graphene import Boolean, Field, Float, Int, List, ObjectType, String
from graphql import GraphQLError, parse
from graphql.language.ast import (
    FieldNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    InlineFragmentNode,
    OperationDefinitionNode,
    SelectionSetNode,
)
from sqlalchemy.exc import SQLAlchemyError

from backend.auth.api_decorators import api_login_required

logger = logging.getLogger(__name__)

_DEFAULT_MAX_DEPTH = 8
_DEFAULT_MAX_FIELDS = 100
_MAX_LIST_LIMIT = 200


# ============ Helpers ============


def _require_authenticated_user(info):
    """Enforce authentication at resolver level as well as blueprint level."""
    context = getattr(info, "context", None)
    if isinstance(context, dict):
        ctx_user = context.get("user")
        if ctx_user is not None and getattr(ctx_user, "is_authenticated", False):
            return ctx_user
    if has_request_context() and getattr(current_user, "is_authenticated", False):
        return current_user
    raise GraphQLError(
        "Authentication required",
        extensions={"code": "GRAPHQL_AUTH_REQUIRED"},
    )


def _validated_limit(limit, *, maximum: int = _MAX_LIST_LIMIT) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise GraphQLError(
            "limit must be an integer",
            extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
        ) from exc
    if value < 1 or value > maximum:
        raise GraphQLError(
            f"limit must be between 1 and {maximum}",
            extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
        )
    return value


def _serialize_json_field(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, default=str)


def _axis_coordinate(node, key: str) -> str | None:
    data = getattr(node, "data", None)
    if isinstance(data, dict) and data.get(key) is not None:
        return str(data[key])
    return None


def _node_to_graphql(node) -> "KnowledgeNodeType":
    pillar_level_id = getattr(node, "pillar_level_id", None)
    created_at = getattr(node, "created_at", None)
    return KnowledgeNodeType(
        uid=getattr(node, "node_id", None) or getattr(node, "uid", None),
        name=getattr(node, "label", None) or getattr(node, "title", None),
        description=getattr(node, "description", None),
        node_type=getattr(node, "node_type", None),
        pillar_id=str(pillar_level_id) if pillar_level_id is not None else None,
        created_at=created_at.isoformat()
        if created_at is not None and hasattr(created_at, "isoformat")
        else (str(created_at) if created_at is not None else None),
        metadata=_serialize_json_field(getattr(node, "node_metadata", None)),
        axis_1=_axis_coordinate(node, "axis_1"),
        axis_2=_axis_coordinate(node, "axis_2"),
        axis_3=_axis_coordinate(node, "axis_3"),
    )


def _edge_to_graphql(edge) -> "KnowledgeEdgeType":
    return KnowledgeEdgeType(
        uid=getattr(edge, "edge_id", None),
        source_id=getattr(edge, "source_node_id", None),
        target_id=getattr(edge, "target_node_id", None),
        relationship_type=getattr(edge, "edge_type", None),
        weight=getattr(edge, "weight", None),
    )


def _simulation_to_graphql(sim) -> "SimulationType":
    created_at = getattr(sim, "created_at", None)
    user_id = getattr(sim, "user_id", None)
    return SimulationType(
        uid=sim.session_id,
        name=sim.name,
        status=sim.status,
        current_step=getattr(sim, "current_step", None),
        created_at=created_at.isoformat()
        if created_at is not None and hasattr(created_at, "isoformat")
        else (str(created_at) if created_at is not None else None),
        user_id=str(user_id) if user_id is not None else None,
    )


def _trace_to_graphql(trace) -> "TraceRunType":
    created_at = getattr(trace, "created_at", None)
    completed_at = getattr(trace, "completed_at", None)
    score = getattr(trace, "confidence", None)
    return TraceRunType(
        run_id=str(trace.run_id),
        status=trace.status,
        created_at=created_at.isoformat()
        if created_at is not None and hasattr(created_at, "isoformat")
        else (str(created_at) if created_at is not None else None),
        completed_at=completed_at.isoformat()
        if completed_at is not None and hasattr(completed_at, "isoformat")
        else (str(completed_at) if completed_at is not None else None),
        input_message=getattr(trace, "input_message", None),
        governance_score=score,
        confidence=score,
        entropy=getattr(trace, "entropy", None),
    )


def _db_error(operation: str) -> GraphQLError:
    logger.exception("GraphQL database failure during %s", operation)
    return GraphQLError(
        "Database query failed",
        extensions={"code": "GRAPHQL_DATABASE_ERROR"},
    )


# ============ Type Definitions ============


class UserType(ObjectType):
    """GraphQL type for User."""

    id = Int()
    username = String()
    email = String()
    role = String()
    is_admin = Boolean()


class KnowledgeNodeType(ObjectType):
    """GraphQL type for Knowledge Graph Node."""

    uid = String()
    name = String()
    description = String()
    node_type = String()
    pillar_id = String()
    created_at = String()
    metadata = String()  # JSON serialized

    # Axis coordinates
    axis_1 = String()
    axis_2 = String()
    axis_3 = String()


class KnowledgeEdgeType(ObjectType):
    """GraphQL type for Knowledge Graph Edge."""

    uid = String()
    source_id = String()
    target_id = String()
    relationship_type = String()
    weight = Float()


class SimulationType(ObjectType):
    """GraphQL type for Simulation."""

    uid = String()
    name = String()
    status = String()
    current_step = Int()
    created_at = String()
    user_id = String()


class TraceRunType(ObjectType):
    """GraphQL type for Trace Run."""

    run_id = String()
    status = String()
    created_at = String()
    completed_at = String()
    input_message = String()
    governance_score = Float(
        description="Governance score for the trace run; null when not measured."
    )
    confidence = Float(
        deprecation_reason=(
            "Deprecated alias of governance_score. Use governance_score instead."
        )
    )
    entropy = Float()


class KAExecutionType(ObjectType):
    """GraphQL type for Knowledge Algorithm Execution."""

    uid = String()
    algorithm_name = String()
    status = String()
    started_at = String()
    completed_at = String()
    execution_time_ms = Int()


# ============ Query Definitions ============


class Query(ObjectType):
    """Root GraphQL Query."""

    # User queries
    me = Field(UserType)

    # Knowledge graph queries
    nodes = List(
        KnowledgeNodeType, pillar=String(), search=String(), limit=Int(default_value=50)
    )
    node = Field(KnowledgeNodeType, uid=String(required=True))
    edges = List(
        KnowledgeEdgeType,
        source_id=String(),
        target_id=String(),
        limit=Int(default_value=100),
    )

    # Simulation queries
    simulations = List(SimulationType, status=String(), limit=Int(default_value=20))
    simulation = Field(SimulationType, uid=String(required=True))

    # Trace queries
    traces = List(TraceRunType, status=String(), limit=Int(default_value=20))
    trace = Field(TraceRunType, run_id=String(required=True))

    # Stats
    node_count = Int()
    edge_count = Int()
    simulation_count = Int()

    def resolve_me(self, info):
        """Get current authenticated user."""
        user = _require_authenticated_user(info)
        return UserType(
            id=user.id,
            username=user.username,
            email=user.email,
            # Single-mode: the one authenticated OS user is the owner (Phase E).
            role="owner",
            is_admin=True,
        )

    def resolve_nodes(self, info, pillar=None, search=None, limit=50):
        """Query knowledge graph nodes."""
        _require_authenticated_user(info)
        bounded_limit = _validated_limit(limit)
        try:
            from extensions import db
            from models import KnowledgeGraphNode

            query = db.session.query(KnowledgeGraphNode)

            if pillar is not None and str(pillar).strip() != "":
                try:
                    pillar_level_id = int(pillar)
                except (TypeError, ValueError) as exc:
                    raise GraphQLError(
                        "pillar must be an integer pillar level ID",
                        extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
                    ) from exc
                query = query.filter(
                    KnowledgeGraphNode.pillar_level_id == pillar_level_id
                )
            if search:
                pattern = f"%{search}%"
                query = query.filter(KnowledgeGraphNode.label.ilike(pattern))

            nodes = query.limit(bounded_limit).all()
            return [_node_to_graphql(n) for n in nodes]
        except SQLAlchemyError as exc:
            raise _db_error("nodes") from exc

    def resolve_node(self, info, uid):
        """Get single node by UID."""
        _require_authenticated_user(info)
        try:
            from extensions import db
            from models import KnowledgeGraphNode

            node = (
                db.session.query(KnowledgeGraphNode)
                .filter(KnowledgeGraphNode.node_id == uid)
                .first()
            )
            if node is None:
                return None
            return _node_to_graphql(node)
        except SQLAlchemyError as exc:
            raise _db_error("node") from exc

    def resolve_edges(self, info, source_id=None, target_id=None, limit=100):
        """Query knowledge graph edges."""
        _require_authenticated_user(info)
        bounded_limit = _validated_limit(limit)
        try:
            from extensions import db
            from models import KnowledgeGraphEdge

            query = db.session.query(KnowledgeGraphEdge)
            if source_id is not None and source_id != "":
                query = query.filter(KnowledgeGraphEdge.source_node_id == source_id)
            if target_id is not None and target_id != "":
                query = query.filter(KnowledgeGraphEdge.target_node_id == target_id)

            edges = query.limit(bounded_limit).all()
            return [_edge_to_graphql(edge) for edge in edges]
        except SQLAlchemyError as exc:
            raise _db_error("edges") from exc

    def resolve_simulations(self, info, status=None, limit=20):
        """Query simulations owned by the authenticated principal."""
        user = _require_authenticated_user(info)
        bounded_limit = _validated_limit(limit)
        try:
            from extensions import db
            from models import SimulationSession

            query = db.session.query(SimulationSession).filter(
                SimulationSession.user_id == user.id
            )
            if status:
                query = query.filter(SimulationSession.status == status)

            sims = (
                query.order_by(SimulationSession.created_at.desc())
                .limit(bounded_limit)
                .all()
            )
            return [_simulation_to_graphql(s) for s in sims]
        except SQLAlchemyError as exc:
            raise _db_error("simulations") from exc

    def resolve_simulation(self, info, uid):
        """Get a single simulation owned by the authenticated principal."""
        user = _require_authenticated_user(info)
        try:
            from extensions import db
            from models import SimulationSession

            sim = (
                db.session.query(SimulationSession)
                .filter(
                    SimulationSession.session_id == uid,
                    SimulationSession.user_id == user.id,
                )
                .first()
            )
            if sim is None:
                return None
            return _simulation_to_graphql(sim)
        except SQLAlchemyError as exc:
            raise _db_error("simulation") from exc

    def resolve_traces(self, info, status=None, limit=20):
        """Query trace runs owned by the authenticated principal."""
        user = _require_authenticated_user(info)
        bounded_limit = _validated_limit(limit)
        try:
            from extensions import db
            from models import TraceRun

            query = db.session.query(TraceRun).filter(TraceRun.user_id == user.id)
            if status:
                query = query.filter(TraceRun.status == status)

            traces = (
                query.order_by(TraceRun.created_at.desc()).limit(bounded_limit).all()
            )
            return [_trace_to_graphql(t) for t in traces]
        except SQLAlchemyError as exc:
            raise _db_error("traces") from exc

    def resolve_trace(self, info, run_id):
        """Get a single trace run owned by the authenticated principal."""
        user = _require_authenticated_user(info)
        try:
            parsed_run_id = uuid.UUID(str(run_id))
        except (TypeError, ValueError) as exc:
            raise GraphQLError(
                "run_id must be a valid UUID",
                extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
            ) from exc
        try:
            from extensions import db
            from models import TraceRun

            trace = (
                db.session.query(TraceRun)
                .filter(TraceRun.run_id == parsed_run_id, TraceRun.user_id == user.id)
                .first()
            )
            if trace is None:
                return None
            return _trace_to_graphql(trace)
        except SQLAlchemyError as exc:
            raise _db_error("trace") from exc

    def resolve_node_count(self, info):
        """Get total node count."""
        _require_authenticated_user(info)
        try:
            from extensions import db
            from models import KnowledgeGraphNode

            return db.session.query(KnowledgeGraphNode).count()
        except SQLAlchemyError as exc:
            raise _db_error("node_count") from exc

    def resolve_edge_count(self, info):
        """Get total edge count."""
        _require_authenticated_user(info)
        try:
            from extensions import db
            from models import KnowledgeGraphEdge

            return db.session.query(KnowledgeGraphEdge).count()
        except SQLAlchemyError as exc:
            raise _db_error("edge_count") from exc

    def resolve_simulation_count(self, info):
        """Get total simulation count owned by the authenticated principal."""
        user = _require_authenticated_user(info)
        try:
            from extensions import db
            from models import SimulationSession

            return (
                db.session.query(SimulationSession)
                .filter(SimulationSession.user_id == user.id)
                .count()
            )
        except SQLAlchemyError as exc:
            raise _db_error("simulation_count") from exc


# ============ Mutation Definitions ============


class CreateSimulation(graphene.Mutation):
    """Create a new simulation."""

    class Arguments:
        name = String(required=True)
        mode = String(default_value="standard")

    simulation = Field(SimulationType)
    success = Boolean()
    error = String()

    def mutate(self, info, name, mode="standard"):
        user = _require_authenticated_user(info)
        trimmed_name = str(name or "").strip()
        if not trimmed_name:
            raise GraphQLError(
                "Simulation name is required",
                extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
            )
        if len(trimmed_name) > 100:
            raise GraphQLError(
                "Simulation name must not exceed 100 characters",
                extensions={"code": "GRAPHQL_INVALID_ARGUMENT"},
            )
        del mode
        try:
            from extensions import db
            from models import SimulationSession

            sim = SimulationSession(
                session_id=str(uuid.uuid4()),
                name=trimmed_name,
                status="active",
                user_id=user.id,
            )
            db.session.add(sim)
            db.session.commit()

            return CreateSimulation(
                simulation=_simulation_to_graphql(sim),
                success=True,
                error=None,
            )
        except SQLAlchemyError:
            from extensions import db

            db.session.rollback()
            logger.exception("GraphQL createSimulation database failure")
            return CreateSimulation(
                simulation=None,
                success=False,
                error="Simulation could not be created",
            )


class Mutation(ObjectType):
    """Root GraphQL Mutation."""

    create_simulation = CreateSimulation.Field()


# ============ Schema ============

schema = graphene.Schema(query=Query, mutation=Mutation)


# ============ Custom GraphQL View ============


def _graphql_error(code: str, message: str, status: int = 400):
    return jsonify({"errors": [{"code": code, "message": message}]}), status


def _bounded_graphql_limit(name: str, default: int, maximum: int) -> int:
    raw = (
        current_app.config.get(name, os.environ.get(name, default))
        if has_app_context()
        else os.environ.get(name, default)
    )
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


def _selection_metrics(
    selection_set: SelectionSetNode | None,
    fragments: dict[str, FragmentDefinitionNode],
    depth: int = 0,
    visited_fragments: frozenset[str] = frozenset(),
) -> tuple[int, int, bool]:
    if selection_set is None:
        return 0, depth, False
    field_count = 0
    max_depth = depth
    has_introspection = False
    for selection in selection_set.selections:
        if isinstance(selection, FieldNode):
            field_count += 1
            field_depth = depth + 1
            max_depth = max(max_depth, field_depth)
            has_introspection = has_introspection or selection.name.value.startswith(
                "__"
            )
            child_count, child_depth, child_introspection = _selection_metrics(
                selection.selection_set,
                fragments,
                field_depth,
                visited_fragments,
            )
            field_count += child_count
            max_depth = max(max_depth, child_depth)
            has_introspection = has_introspection or child_introspection
        elif isinstance(selection, InlineFragmentNode):
            child_count, child_depth, child_introspection = _selection_metrics(
                selection.selection_set,
                fragments,
                depth,
                visited_fragments,
            )
            field_count += child_count
            max_depth = max(max_depth, child_depth)
            has_introspection = has_introspection or child_introspection
        elif isinstance(selection, FragmentSpreadNode):
            name = selection.name.value
            if name in visited_fragments or name not in fragments:
                continue
            child_count, child_depth, child_introspection = _selection_metrics(
                fragments[name].selection_set,
                fragments,
                depth,
                visited_fragments | {name},
            )
            field_count += child_count
            max_depth = max(max_depth, child_depth)
            has_introspection = has_introspection or child_introspection
    return field_count, max_depth, has_introspection


def _validate_graphql_query(query: str):
    if not isinstance(query, str) or not query.strip():
        return _graphql_error("GRAPHQL_INVALID_QUERY", "GraphQL query is invalid")
    try:
        document = parse(query)
    except GraphQLError:
        return _graphql_error("GRAPHQL_INVALID_QUERY", "GraphQL query is invalid")

    fragments = {
        definition.name.value: definition
        for definition in document.definitions
        if isinstance(definition, FragmentDefinitionNode)
    }
    field_count = 0
    max_depth = 0
    has_introspection = False
    for definition in document.definitions:
        if not isinstance(definition, OperationDefinitionNode):
            continue
        count, depth, introspection = _selection_metrics(
            definition.selection_set,
            fragments,
        )
        field_count += count
        max_depth = max(max_depth, depth)
        has_introspection = has_introspection or introspection

    allow_introspection = (
        current_app.config.get("GRAPHQL_ALLOW_INTROSPECTION")
        if has_app_context()
        else None
    )
    if allow_introspection is None:
        allow_introspection = os.environ.get("FLASK_ENV", "production") != "production"
    if has_introspection and not bool(allow_introspection):
        return _graphql_error(
            "GRAPHQL_INTROSPECTION_DISABLED",
            "GraphQL introspection is disabled",
        )
    if max_depth > _bounded_graphql_limit("GRAPHQL_MAX_DEPTH", _DEFAULT_MAX_DEPTH, 32):
        return _graphql_error(
            "GRAPHQL_DEPTH_EXCEEDED", "GraphQL query depth exceeds the limit"
        )
    if field_count > _bounded_graphql_limit(
        "GRAPHQL_MAX_FIELDS", _DEFAULT_MAX_FIELDS, 1000
    ):
        return _graphql_error(
            "GRAPHQL_COMPLEXITY_EXCEEDED",
            "GraphQL query complexity exceeds the limit",
        )
    return None


def _public_graphql_errors(errors) -> list[dict[str, str]]:
    """Return safe public GraphQL errors without leaking internal details."""
    public_errors: list[dict[str, str]] = []
    for error in errors:
        logger.warning("GraphQL execution error", exc_info=error)
        extensions = getattr(error, "extensions", None)
        code = extensions.get("code") if isinstance(extensions, dict) else None
        if (
            isinstance(error, GraphQLError)
            and isinstance(code, str)
            and code.startswith("GRAPHQL_")
        ):
            public_errors.append({"code": code, "message": error.message})
        else:
            public_errors.append(
                {
                    "code": "GRAPHQL_EXECUTION_FAILED",
                    "message": "GraphQL execution failed",
                }
            )
    return public_errors


def graphql_view():
    """Custom GraphQL view to handle requests without flask-graphql."""
    if request.method == "GET":
        # Return simple message for browser access
        return "GraphQL API is running. Use POST to query.", 200

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "query" not in data:
        return _graphql_error("GRAPHQL_INVALID_REQUEST", "No query provided")

    query = data.get("query")
    variables = data.get("variables")
    if variables is not None and not isinstance(variables, dict):
        return _graphql_error(
            "GRAPHQL_INVALID_VARIABLES", "GraphQL variables must be an object"
        )
    validation_error = _validate_graphql_query(query)
    if validation_error:
        return validation_error

    context_value = {"user": current_user}
    result = schema.execute(
        query,
        variable_values=variables,
        context_value=context_value,
    )

    response_data = {}
    if result.data is not None:
        response_data["data"] = result.data
    if result.errors:
        response_data["errors"] = _public_graphql_errors(result.errors)

    return jsonify(response_data)


# ============ Blueprint Registration ============

graphql_bp = Blueprint("graphql", __name__)


@graphql_bp.before_request
@api_login_required
def require_graphql_authentication():
    """Require a server-authenticated principal for GraphQL operations."""
    return None


@graphql_bp.route("/graphql", methods=["GET", "POST"])
def handle_graphql():
    return graphql_view()


def register_graphql(app):
    """Register GraphQL endpoint with Flask app."""
    app.register_blueprint(graphql_bp)
    logger.info("GraphQL API registered at /graphql")
