"""Graph store for the axis managers, on the app-owned ``ukg_nodes``/``ukg_edges`` tables.

The axis managers in ``core/axes`` (Sector, Honeycomb, Branch, Regulatory,
Compliance) were written against a ``db_manager`` with eight operations and a
``graph_manager`` with three. Nothing in the product implemented them, so
``app.config['AXIS_SYSTEM']`` was never set and the Compliance standards,
Regulatory, Methods and Honeycomb APIs all answered 503.

``AxisGraphStore`` implements that protocol (the same one the in-memory fake
in ``tests/unit/test_axis_manager_contracts.py`` pins) over the local SQL
database. A node is returned as one flat dict: its columns plus every
property kept in the ``attributes`` JSON column, with ``id`` defaulting to the
``uid``. Edges carry ``source_id``/``target_id`` (node uids), which is what
the axis managers read.

Failures raise. The store never answers "nothing found" for a query that
did not run.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Iterable, Optional

from sqlalchemy.orm import aliased

from extensions import db
from models import Edge, Node

NODE_COLUMNS = ("uid", "node_type", "label", "description", "axis_number")
EDGE_COLUMNS = ("uid", "edge_type", "weight")
_EDGE_ENDPOINT_KEYS = ("source_id", "target_id", "source_uid", "target_uid")


def _json_safe(values: dict[str, Any]) -> dict[str, Any]:
    # Axis managers pass ISO strings for timestamps; anything else that JSON
    # cannot hold is stored as its string form rather than rejected.
    return json.loads(json.dumps(values, default=str))


class AxisGraphStore:
    """``db_manager`` protocol for the axis managers."""

    def __init__(self, session: Any = None) -> None:
        self._session = session

    @property
    def session(self) -> Any:
        return self._session if self._session is not None else db.session

    # -- nodes -----------------------------------------------------------------

    def add_node(self, data: dict[str, Any]) -> dict[str, Any]:
        node_type = data.get("node_type")
        if not node_type:
            raise ValueError("node_type is required")
        uid = str(data.get("uid") or f"node_{uuid.uuid4().hex}")
        label = str(data.get("label") or data.get("name") or uid)
        attributes = {
            key: value for key, value in data.items() if key not in NODE_COLUMNS
        }
        attributes.setdefault("id", uid)
        node = Node(
            uid=uid,
            node_type=str(node_type),
            label=label,
            description=data.get("description"),
            axis_number=int(data.get("axis_number") or 0),
            attributes=_json_safe(attributes),
        )
        self._commit(node)
        return self._node_dict(node)

    def get_node(self, uid: str) -> Optional[dict[str, Any]]:
        node = self.session.query(Node).filter(Node.uid == uid).first()
        return self._node_dict(node) if node is not None else None

    def get_node_by_id(self, node_id: str) -> Optional[dict[str, Any]]:
        found = self.get_nodes_by_properties({"id": node_id}, limit=1)
        return found[0] if found else None

    def get_nodes_by_properties(
        self, properties: dict[str, Any], limit: Optional[int] = None
    ) -> list[dict[str, Any]]:
        query = self.session.query(Node)
        attribute_filters: dict[str, Any] = {}
        for key, value in properties.items():
            if key in NODE_COLUMNS:
                query = query.filter(getattr(Node, key) == value)
            else:
                attribute_filters[key] = value
        matches: list[dict[str, Any]] = []
        for node in query.order_by(Node.id).all():
            flat = self._node_dict(node)
            if all(flat.get(key) == value for key, value in attribute_filters.items()):
                matches.append(flat)
                if limit is not None and len(matches) >= limit:
                    break
        return matches

    # -- edges -----------------------------------------------------------------

    def add_edge(self, data: dict[str, Any]) -> dict[str, Any]:
        edge_type = data.get("edge_type")
        if not edge_type:
            raise ValueError("edge_type is required")
        source_uid = data.get("source_id") or data.get("source_uid")
        target_uid = data.get("target_id") or data.get("target_uid")
        source = self.session.query(Node).filter(Node.uid == source_uid).first()
        target = self.session.query(Node).filter(Node.uid == target_uid).first()
        if source is None or target is None:
            missing = source_uid if source is None else target_uid
            raise LookupError(f"edge endpoint node not found: {missing}")
        attributes = {
            key: value
            for key, value in data.items()
            if key not in EDGE_COLUMNS and key not in _EDGE_ENDPOINT_KEYS
        }
        edge = Edge(
            uid=str(data.get("uid") or f"edge_{uuid.uuid4().hex}"),
            edge_type=str(edge_type),
            weight=float(data.get("weight", 1.0)),
            source_node_id=source.id,
            target_node_id=target.id,
            attributes=_json_safe(attributes),
        )
        self._commit(edge)
        return self._edge_dict(edge, source.uid, target.uid)

    def get_edges_between(
        self,
        source_uid: str,
        target_uid: str,
        edge_types: Optional[Iterable[str]] = None,
    ) -> list[dict[str, Any]]:
        return self._edges(
            source_uid=source_uid, target_uid=target_uid, edge_types=edge_types
        )

    def get_outgoing_edges(
        self, uid: str, edge_types: Optional[Iterable[str]] = None
    ) -> list[dict[str, Any]]:
        return self._edges(source_uid=uid, edge_types=edge_types)

    def get_incoming_edges(
        self, uid: str, edge_types: Optional[Iterable[str]] = None
    ) -> list[dict[str, Any]]:
        return self._edges(target_uid=uid, edge_types=edge_types)

    # -- helpers ---------------------------------------------------------------

    def _edges(
        self,
        *,
        source_uid: Optional[str] = None,
        target_uid: Optional[str] = None,
        edge_types: Optional[Iterable[str]] = None,
    ) -> list[dict[str, Any]]:
        source = aliased(Node)
        target = aliased(Node)
        query = (
            self.session.query(Edge, source.uid, target.uid)
            .join(source, Edge.source_node_id == source.id)
            .join(target, Edge.target_node_id == target.id)
        )
        if source_uid is not None:
            query = query.filter(source.uid == source_uid)
        if target_uid is not None:
            query = query.filter(target.uid == target_uid)
        types = list(edge_types) if edge_types else []
        if types:
            query = query.filter(Edge.edge_type.in_(types))
        return [
            self._edge_dict(edge, from_uid, to_uid)
            for edge, from_uid, to_uid in query.order_by(Edge.id).all()
        ]

    def _commit(self, record: Any) -> None:
        session = self.session
        session.add(record)
        try:
            session.commit()
        except Exception:
            session.rollback()
            raise

    @staticmethod
    def _node_dict(node: Any) -> dict[str, Any]:
        flat: dict[str, Any] = dict(node.attributes or {})
        flat.update(
            uid=node.uid,
            node_type=node.node_type,
            label=node.label,
            description=node.description,
            axis_number=node.axis_number,
        )
        flat.setdefault("id", node.uid)
        return flat

    @staticmethod
    def _edge_dict(edge: Any, source_uid: str, target_uid: str) -> dict[str, Any]:
        flat: dict[str, Any] = dict(edge.attributes or {})
        flat.update(
            uid=edge.uid,
            edge_type=edge.edge_type,
            weight=edge.weight,
            source_id=source_uid,
            target_id=target_uid,
            source_uid=source_uid,
            target_uid=target_uid,
        )
        return flat


class AxisGraphManager:
    """``graph_manager`` protocol: the same store, with status envelopes on writes."""

    def __init__(self, store: AxisGraphStore) -> None:
        self.store = store

    def add_node(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"status": "success", "node": self.store.add_node(data)}

    def add_edge(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"status": "success", "edge": self.store.add_edge(data)}

    def get_outgoing_edges(
        self, uid: str, edge_types: Optional[Iterable[str]] = None
    ) -> list[dict[str, Any]]:
        return self.store.get_outgoing_edges(uid, edge_types)
