"""
Universal Knowledge Graph (UKG) System - Axis 13: Time

This module implements the Time axis for the UKG system,
providing temporal context for knowledge and enabling historical,
present, and future time mapping.
"""

import logging
import uuid
from datetime import datetime, UTC
from typing import Dict, List, Any, Optional
from extensions import db
from models import TimeContext, KnowledgeNode

logger = logging.getLogger(__name__)

# Axis 13 descriptors kept in TimeContext.attributes (the table's columns are
# name, start_time, end_time and tenant_id).
DESCRIPTOR_FIELDS = ("time_type", "granularity", "recurring", "parent_time_id")


def _attributes(time_context: TimeContext) -> Dict[str, Any]:
    value = time_context.attributes
    return dict(value) if isinstance(value, dict) else {}


def _as_datetime(value: Any) -> Any:
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def _context_dict(time_context: TimeContext) -> Dict[str, Any]:
    """Serialize a time context with the axis-13 field names callers use."""
    result = time_context.to_dict()
    attributes = _attributes(time_context)
    for field in DESCRIPTOR_FIELDS:
        result[field] = attributes.get(field)
    result["start_date"] = result["start_time"]
    result["end_date"] = result["end_time"]
    return result


def _matches(time_context: TimeContext, **expected: Any) -> bool:
    attributes = _attributes(time_context)
    return all(attributes.get(key) == value for key, value in expected.items())


def _merged_attributes(base: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    if isinstance(data.get("attributes"), dict):
        merged.update(data["attributes"])
    for field in DESCRIPTOR_FIELDS:
        if field in data:
            merged[field] = data[field]
    return merged


class TimeAxis:
    """Handler for Axis 13: Time - Temporal Context"""

    def __init__(self):
        """Initialize the Time axis handler."""
        self.axis_number = 13
        self.axis_name = "Time"
        self.description = (
            "Temporal context for knowledge elements, projects, and career paths"
        )

        # Time granularity levels
        self.granularity_levels = [
            "millennium",
            "century",
            "decade",
            "year",
            "quarter",
            "month",
            "week",
            "day",
            "hour",
            "minute",
            "second",
        ]

        # Time context types
        self.context_types = [
            "historical",
            "current",
            "future",
            "project",
            "career_stage",
            "task",
            "deadline",
            "milestone",
            "recurring",
            "seasonal",
            "indefinite",
        ]

    def navigate(self, **kwargs) -> Dict[str, Any]:
        """
        Navigate the Time axis based on provided parameters.

        Parameters:
        - time_id (int): ID of a specific time context
        - time_type (str): Type of time context (e.g., "historical", "project", "career_stage")
        - start_date (datetime): Start date/time for filtering
        - end_date (datetime): End date/time for filtering
        - reference_date (datetime): Reference date for relative time queries
        - granularity (str): Time granularity (e.g., "year", "month", "day")
        - include_nodes (bool): Whether to include associated knowledge nodes

        Returns:
        - Dict containing the navigation results
        """
        time_id = kwargs.get("time_id")
        time_type = kwargs.get("time_type")
        start_date = kwargs.get("start_date")
        end_date = kwargs.get("end_date")
        reference_date = kwargs.get("reference_date", datetime.now(UTC))
        granularity = kwargs.get("granularity")
        include_nodes = kwargs.get("include_nodes", False)

        try:
            query = db.session.query(TimeContext)
            if time_id is not None:
                query = query.filter(TimeContext.id == time_id)
            if start_date is not None:
                query = query.filter(TimeContext.end_time >= start_date)
            if end_date is not None:
                query = query.filter(TimeContext.start_time <= end_date)

            descriptors = {
                key: value
                for key, value in (
                    ("time_type", time_type),
                    ("granularity", granularity),
                )
                if value is not None
            }
            time_contexts = [
                tc
                for tc in query.order_by(TimeContext.start_time).all()
                if _matches(tc, **descriptors)
            ]

            result_data: Dict[str, Any] = {
                "axis": self.axis_number,
                "name": self.axis_name,
                "time_contexts": [_context_dict(tc) for tc in time_contexts],
                "count": len(time_contexts),
                "reference_date": reference_date.isoformat()
                if reference_date
                else None,
            }

            if include_nodes and time_contexts:
                nodes = (
                    db.session.query(KnowledgeNode)
                    .filter(
                        KnowledgeNode.time_context_id.in_(
                            [tc.id for tc in time_contexts]
                        )
                    )
                    .all()
                )
                result_data["knowledge_nodes"] = [node.to_dict() for node in nodes]
                result_data["node_count"] = len(nodes)

            return result_data

        except Exception as e:
            logger.error(f"Error navigating Time axis: {str(e)}")
            return {"axis": self.axis_number, "name": self.axis_name, "error": str(e)}

    def get_time_context(self, time_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve a specific time context by its ID."""
        try:
            time_context = db.session.get(TimeContext, time_id)
            return _context_dict(time_context) if time_context else None
        except Exception as e:
            logger.error(f"Error retrieving time context {time_id}: {str(e)}")
            return None

    def create_time_context(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Create a new time context.

        Required: name, time_type, start_date. Optional: end_date,
        granularity (default "day"), recurring, parent_time_id, attributes.
        """
        try:
            for field in ("name", "time_type", "start_date"):
                if field not in data:
                    return {
                        "success": False,
                        "error": f"Missing required field: {field}",
                    }

            attributes = _merged_attributes(
                {"granularity": "day", "recurring": False},
                data,
            )
            time_context = TimeContext(
                uid=str(uuid.uuid4()),
                name=data["name"],
                start_time=_as_datetime(data["start_date"]),
                end_time=_as_datetime(data.get("end_date")),
                attributes=attributes,
            )

            db.session.add(time_context)
            db.session.commit()

            return {"success": True, "time_context": _context_dict(time_context)}

        except Exception as e:
            db.session.rollback()
            logger.error(f"Error creating time context: {str(e)}")
            return {"success": False, "error": str(e)}

    def update_time_context(self, time_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        """Update name, dates, descriptors or attributes of a time context."""
        try:
            time_context = db.session.get(TimeContext, time_id)
            if not time_context:
                return {
                    "success": False,
                    "error": f"Time context with ID {time_id} not found",
                }

            if "name" in data:
                time_context.name = data["name"]
            if "start_date" in data:
                time_context.start_time = _as_datetime(data["start_date"])
            if "end_date" in data:
                time_context.end_time = _as_datetime(data["end_date"])
            if "attributes" in data or any(
                field in data for field in DESCRIPTOR_FIELDS
            ):
                time_context.attributes = _merged_attributes(
                    _attributes(time_context), data
                )

            db.session.commit()

            return {"success": True, "time_context": _context_dict(time_context)}

        except Exception as e:
            db.session.rollback()
            logger.error(f"Error updating time context {time_id}: {str(e)}")
            return {"success": False, "error": str(e)}

    def _contexts(self, **expected: Any) -> List[TimeContext]:
        """Time contexts whose attributes match, ordered by start time."""
        rows = db.session.query(TimeContext).order_by(TimeContext.start_time).all()
        return [row for row in rows if _matches(row, **expected)]

    def get_career_timeline(
        self, persona_id: str, include_nodes: bool = False
    ) -> Dict[str, Any]:
        """Get a timeline of career stages for a specific persona."""
        try:
            career_stages = self._contexts(
                time_type="career_stage", persona_id=persona_id
            )
            now = datetime.now(UTC).replace(tzinfo=None)

            timeline_data: Dict[str, Any] = {
                "persona_id": persona_id,
                "career_stages": [_context_dict(stage) for stage in career_stages],
                "total_years": sum(
                    ((stage.end_time or now) - stage.start_time).days / 365
                    for stage in career_stages
                    if stage.start_time
                ),
                "stage_count": len(career_stages),
            }

            if include_nodes and career_stages:
                nodes = (
                    db.session.query(KnowledgeNode)
                    .filter(
                        KnowledgeNode.time_context_id.in_(
                            [stage.id for stage in career_stages]
                        )
                    )
                    .all()
                )
                timeline_data["knowledge_nodes"] = [node.to_dict() for node in nodes]

            return {"success": True, "timeline": timeline_data}

        except Exception as e:
            logger.error(
                f"Error getting career timeline for persona {persona_id}: {str(e)}"
            )
            return {"success": False, "error": str(e)}

    def get_project_timeline(self, project_id: str) -> Dict[str, Any]:
        """Get a timeline for a specific project, including tasks and milestones."""
        try:
            projects = self._contexts(time_type="project", project_id=project_id)
            if not projects:
                return {
                    "success": False,
                    "error": f"Project with ID {project_id} not found",
                }
            project = projects[0]

            items = [
                item
                for item in self._contexts(parent_time_id=project.id)
                if _attributes(item).get("time_type") in ("task", "milestone")
            ]
            tasks = [
                item for item in items if _attributes(item).get("time_type") == "task"
            ]
            milestones = [
                item
                for item in items
                if _attributes(item).get("time_type") == "milestone"
            ]
            now = datetime.now(UTC).replace(tzinfo=None)

            timeline_data = {
                "project": _context_dict(project),
                "tasks": [_context_dict(item) for item in tasks],
                "milestones": [_context_dict(item) for item in milestones],
                "duration_days": ((project.end_time or now) - project.start_time).days
                if project.start_time
                else None,
                "completion_percentage": self._calculate_project_completion(
                    project, items
                ),
            }

            return {"success": True, "timeline": timeline_data}

        except Exception as e:
            logger.error(f"Error getting project timeline for {project_id}: {str(e)}")
            return {"success": False, "error": str(e)}

    def _calculate_project_completion(
        self, project: TimeContext, tasks: List[TimeContext]
    ) -> float:
        """Calculate project completion percentage (0-100) from completed tasks."""
        if not tasks:
            return 0.0

        completed_tasks = [
            task for task in tasks if _attributes(task).get("status") == "completed"
        ]

        return (len(completed_tasks) / len(tasks)) * 100

    def get_historical_periods(
        self, start_year: Optional[int] = None, end_year: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get historical time periods within an optional year range."""
        try:
            range_start = datetime(start_year, 1, 1) if start_year is not None else None
            range_end = datetime(end_year, 12, 31) if end_year is not None else None
            periods = [
                period
                for period in self._contexts(time_type="historical")
                if (
                    range_start is None
                    or (period.end_time is not None and period.end_time >= range_start)
                )
                and (
                    range_end is None
                    or (
                        period.start_time is not None and period.start_time <= range_end
                    )
                )
            ]

            return {
                "success": True,
                "periods": [_context_dict(period) for period in periods],
                "count": len(periods),
                "start_year": start_year,
                "end_year": end_year,
            }

        except Exception as e:
            logger.error(f"Error getting historical periods: {str(e)}")
            return {"success": False, "error": str(e)}
