"""PRV-04. Fictional records in disposable Flask sessions and support artifacts."""

import json
import zipfile

import pytest

from backend.governed_execution.contracts import GovernedStage, GovernedStageStatus
from backend.governed_execution.public_trace import present_stage_event
from backend.observability import support_bundle
from extensions import db
from models import ChatMessage, ChatSession, SimulationSession
from tests.conftest import seed_login_session
from tests.integration.test_pr90_support_rotation import SUPPORT

PROFILE = "/api/v1/user/data/export"
CHAT = "/api/v1/gdpr/export"
SUMMARY = "/api/v1/system/diagnostics/summary"
CASES = {
    "fixture_alpha": ("SimulatedChartA41", "FictionalVisitA19"),
    "fixture_beta": ("SimulatedChartB56", "FictionalVisitB73"),
}


@pytest.fixture
def owners(app):
    accounts = {}
    for name, (chart, visit) in CASES.items():
        client = app.test_client()
        user_id = seed_login_session(client, app, username=name)
        accounts[name] = client, user_id
        session = ChatSession(user_id=user_id)
        session.messages.append(ChatMessage(role="user", content=f"Visit {visit}"))
        db.session.add_all(
            [
                session,
                SimulationSession(
                    session_id=f"session-{name}",
                    user_id=user_id,
                    status="completed",
                    results={"patient_record": chart},
                ),
            ]
        )
    db.session.commit()
    assert len({user_id for _, user_id in accounts.values()}) == len(CASES)
    return accounts


def _assert_private_fields_absent(text):
    for chart, visit in CASES.values():
        assert chart not in text and visit not in text


def test_anonymous_requests_cannot_read_profiles_or_diagnostics(app, owners):
    with app.app_context(), app.test_client() as anonymous:
        for method, path in (
            ("GET", PROFILE),
            ("POST", CHAT),
            ("GET", SUMMARY),
            ("POST", f"{SUPPORT}/preview"),
            ("POST", f"{SUPPORT}/export"),
        ):
            with anonymous.open(path, method=method) as response:
                assert response.status_code == 401, path
                assert response.get_json()["code"] == "UNAUTHORIZED"
                _assert_private_fields_absent(response.get_data(as_text=True))


def test_each_local_session_exports_only_its_own_results_and_messages(app, owners):
    for name, (client, user_id) in owners.items():
        chart, visit = CASES[name]
        # Keep Flask-Login's current user independent of the other session.
        with (
            app.app_context(),
            client.get(PROFILE) as profile,
            client.post(CHAT) as chat,
        ):
            assert profile.status_code == chat.status_code == 200
            results, history = profile.get_json(), chat.get_json()
            assert results["profile"]["id"] == history["user_profile"]["id"] == user_id
            assert (
                results["profile"]["username"]
                == history["user_profile"]["username"]
                == name
            )
            assert results["simulation_count"] == 1
            assert results["simulations"] == [
                {
                    "session_id": f"session-{name}",
                    "status": "completed",
                    "results": {"patient_record": chart},
                }
            ]
            (session,) = history["chat_sessions"]
            (message,) = session["messages"]
            assert message["content"] == f"Visit {visit}"
            for response, allowed in ((profile, chart), (chat, visit)):
                assert "attachment" in response.headers["Content-Disposition"]
                text = response.get_data(as_text=True) + str(response.headers)
                assert all(other not in text for other in CASES if other != name)
                _assert_private_fields_absent(text.replace(allowed, "", 1))


def test_support_copy_and_public_trace_exclude_both_records(
    app, owners, tmp_path, monkeypatch
):
    monkeypatch.setattr(app.extensions["dle_runtime"], "runtime_root", tmp_path)
    monkeypatch.setattr(support_bundle, "run_command", lambda *a, **kw: "unavailable")
    monkeypatch.setattr(support_bundle, "resource_snapshot", lambda root, **_kw: {})
    monkeypatch.setattr(support_bundle, "system_snapshot", lambda **_kw: {})
    monkeypatch.setattr(support_bundle, "safe_environment", lambda: {})
    monkeypatch.setattr(support_bundle.socket, "gethostname", lambda: "fixture")
    logs = tmp_path / "logs"
    logs.mkdir()
    # Deliberately include private content in the input log. Both safe trace
    # IDs must survive projection so an empty support copy cannot pass.
    with (logs / "app.log").open("w", encoding="utf-8") as log:
        for index, (chart, visit) in enumerate(CASES.values()):
            stage = GovernedStage(
                name="layer_2_retrieve_context",
                stage_type="reasoning_layer",
                inputs={"prompt": f"Visit {visit}"},
            )
            stage.finish(
                GovernedStageStatus.COMPLETED, outputs={"retrieved_text": chart}
            )
            event = present_stage_event(f"fixture-trace-{index}", stage, sequence=1)
            assert event["status"] == "completed"
            _assert_private_fields_absent(json.dumps(event))
            record = {
                "trace_id": event["run_id"],
                "message": stage.inputs["prompt"],
                "details": stage.outputs,
            }
            line = json.dumps(record)
            assert chart in line and visit in line
            log.write(line + "\n")

    client, _ = owners["fixture_alpha"]
    with (
        app.app_context(),
        client.get(SUMMARY) as summary,
        client.post(f"{SUPPORT}/preview") as preview,
    ):
        assert summary.status_code == preview.status_code == 200
        _assert_private_fields_absent(summary.get_data(as_text=True))
        _assert_private_fields_absent(preview.get_data(as_text=True))
        reviewed = preview.get_json()
        assert not reviewed["user_content_included"] and not reviewed["archive_created"]
        with client.post(
            f"{SUPPORT}/export",
            json={
                "confirm": True,
                "preview_fingerprint": reviewed["preview_fingerprint"],
            },
        ) as receipt:
            assert receipt.status_code == 201
            _assert_private_fields_absent(receipt.get_data(as_text=True))
            artifact = receipt.get_json()
    root = tmp_path / "support-bundles"
    _assert_private_fields_absent(
        (root / artifact["sidecar_name"]).read_text(encoding="ascii")
    )
    with zipfile.ZipFile(root / artifact["artifact_name"]) as archive:
        for name in archive.namelist():
            _assert_private_fields_absent(name)
            _assert_private_fields_absent(archive.read(name).decode("utf-8"))
        rows = archive.read("logs/app.log").splitlines()
        assert [json.loads(row)["trace_id"] for row in rows] == [
            "fixture-trace-0",
            "fixture-trace-1",
        ]
