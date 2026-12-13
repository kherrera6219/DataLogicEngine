"""Axis 13 works against the real ukg_time_contexts table."""

from datetime import datetime

from core.axes.axis13_time import TimeAxis


def test_create_navigate_and_update_time_contexts(app):
    with app.app_context():
        axis = TimeAxis()
        created = axis.create_time_context(
            {
                "name": "Renaissance",
                "time_type": "historical",
                "start_date": "1400-01-01T00:00:00",
                "end_date": "1600-12-31T00:00:00",
                "granularity": "century",
                "attributes": {"region": "Europe"},
            }
        )
        assert created["success"] is True, created
        context = created["time_context"]
        assert context["time_type"] == "historical"
        assert context["granularity"] == "century"
        assert context["attributes"]["region"] == "Europe"
        assert context["start_date"].startswith("1400-01-01")

        found = axis.navigate(time_type="historical", start_date=datetime(1500, 1, 1))
        assert [item["name"] for item in found["time_contexts"]] == ["Renaissance"]
        assert axis.navigate(time_type="project")["count"] == 0

        updated = axis.update_time_context(context["id"], {"granularity": "decade"})
        assert updated["time_context"]["granularity"] == "decade"
        assert updated["time_context"]["attributes"]["region"] == "Europe"

        periods = axis.get_historical_periods(start_year=1450, end_year=1500)
        assert periods["count"] == 1
        assert axis.get_historical_periods(start_year=1700)["count"] == 0


def test_project_and_career_timelines(app):
    with app.app_context():
        axis = TimeAxis()
        project = axis.create_time_context(
            {
                "name": "Launch",
                "time_type": "project",
                "start_date": "2026-01-01T00:00:00",
                "attributes": {"project_id": "p-1"},
            }
        )["time_context"]
        for name, kind, status in (
            ("Build", "task", "completed"),
            ("Ship", "task", "open"),
            ("GA", "milestone", None),
        ):
            attributes = {"status": status} if status else {}
            assert axis.create_time_context(
                {
                    "name": name,
                    "time_type": kind,
                    "start_date": "2026-02-01T00:00:00",
                    "parent_time_id": project["id"],
                    "attributes": attributes,
                }
            )["success"]

        timeline = axis.get_project_timeline("p-1")
        assert timeline["success"] is True, timeline
        assert sorted(item["name"] for item in timeline["timeline"]["tasks"]) == [
            "Build",
            "Ship",
        ]
        assert [item["name"] for item in timeline["timeline"]["milestones"]] == ["GA"]
        assert axis.get_project_timeline("missing")["success"] is False

        assert axis.create_time_context(
            {
                "name": "Analyst",
                "time_type": "career_stage",
                "start_date": "2020-01-01T00:00:00",
                "end_date": "2022-01-01T00:00:00",
                "attributes": {"persona_id": "persona-1"},
            }
        )["success"]
        career = axis.get_career_timeline("persona-1")
        assert career["success"] is True, career
        assert career["timeline"]["stage_count"] == 1
        assert round(career["timeline"]["total_years"]) == 2
