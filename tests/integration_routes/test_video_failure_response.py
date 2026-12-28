"""Video failures have a fixed wire format and bounded public reasons."""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.routes import multimodal_routes
from backend.services.video_service import VideoAnalysisError


@pytest.mark.parametrize(
    "reason",
    [
        "No readable video frames were found",
        "Vision analysis is unavailable",
        "Vision analysis could not be completed",
        "The vision provider did not return an analysis",
        "Video analysis was unsuccessful",
        "private fixture detail",
    ],
)
def test_video_rejection_only_returns_public_reasons(
    authenticated_client, monkeypatch, reason
):
    analyze = AsyncMock(side_effect=VideoAnalysisError(reason))
    monkeypatch.setattr(
        multimodal_routes, "video_service", SimpleNamespace(analyze_video=analyze)
    )
    video = b"\x00\x00\x00\x18ftypmp42synthetic"
    reply = authenticated_client.post(
        "/api/v1/multimodal/video/analyze",
        data={"file": (BytesIO(video), "test.mp4", "video/mp4")},
    )
    analyze.assert_awaited_once_with(video)
    assert reply.status_code == 422
    assert reply.get_json() == {
        "success": False,
        "code": "VIDEO_ANALYSIS_FAILED",
        "error": "Video analysis was unsuccessful"
        if reason == "private fixture detail"
        else reason,
    }
