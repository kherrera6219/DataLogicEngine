"""QUA-02. Verify the failure outcomes of revised exception handlers."""

from io import BytesIO
from unittest.mock import AsyncMock, patch

from flask import after_this_request
import pytest

from backend.llm_gateway import api
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.routes import multimodal_routes
from extensions import db
from models import GatewayAsyncRun, LLMProviderUsage
from tests.integration.test_pr90_gateway_worker import _queue


@pytest.mark.parametrize("committed", [False, True], ids=["rollback", "lost-ack"])
def test_uncertain_job_claim_stops_dispatch_and_replay(
    app, monkeypatch, caplog, committed
):
    job_id = _queue()
    dispatch = AsyncMock()
    monkeypatch.setattr(api, "execute_gateway_job_payload", dispatch)
    commit = db.session.commit
    interrupted = False

    def interrupt_first_commit():
        nonlocal interrupted
        if interrupted:
            return commit()
        interrupted = True
        if committed:
            commit()
        raise OSError("private-claim-fault")

    runner = GatewayJobRunner(app)
    try:
        with patch.object(db.session, "commit", interrupt_first_commit):
            runner._run(str(job_id))
        # A second delivery must see a durable failure in both cases.
        runner._run(str(job_id))
        row = db.session.get(GatewayAsyncRun, job_id)
        assert row.status == "failed" and row.completed_at is not None
        assert row.error_code == "GATEWAY_JOB_CLAIM_FAILED"
        assert row.attempt_count == int(committed)
        assert (row.started_at is not None) is committed
        assert "private-claim-fault" not in caplog.text + row.error_message
        assert str(job_id) in caplog.text and row.error_code in caplog.text
        dispatch.assert_not_awaited()
        assert LLMProviderUsage.query.count() == 0
    finally:
        runner.stop()


def test_unexpected_video_failure_is_logged_and_returned_as_an_internal_error(
    authenticated_client, monkeypatch, caplog
):
    route_errors = []

    async def fail_analysis(video):
        # Observe this route's own refusal before the global 5xx sanitizer.
        @after_this_request
        def capture_route_error(response):
            route_errors.append((response.status_code, response.get_json()))
            return response

        raise OSError("private-video-fault")

    analyze = AsyncMock(side_effect=fail_analysis)
    monkeypatch.setattr(multimodal_routes.video_service, "analyze_video", analyze)
    video = b"\x00\x00\x00\x18ftypmp42synthetic"
    with BytesIO(video) as upload:
        reply = authenticated_client.post(
            "/api/v1/multimodal/video/analyze",
            data={"file": (upload, "synthetic.mp4", "video/mp4")},
        )
    analyze.assert_awaited_once_with(video)
    assert route_errors == [
        (500, {"success": False, "error": "Internal video analysis error"})
    ]
    assert reply.status_code == 500
    assert reply.get_json() == {
        "success": False,
        "error": "An internal error occurred. Please try again later.",
    }
    assert "Video analysis failed" in caplog.text
    assert "private-video-fault" not in caplog.text
