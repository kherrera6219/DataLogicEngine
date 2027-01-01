"""OBS-05. Follow synthetic failures through rotating logs and owner-approved copies."""

import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import shutil
import zipfile

from flask import Flask
import pytest

from backend.governed_execution.contracts import GovernedStage, GovernedStageStatus
from backend.governed_execution.public_trace import present_stage_event
from backend.logging_config import configure_structured_logging
from backend.middleware.correlation_id import CorrelationIdMiddleware
from backend.observability import support_bundle

BEFORE = "request-before-rotation"
AFTER = "request-after-rotation"
EXPORT = "request-for-export"
PRIVATE = "Obs05Private"
SUPPORT = "/api/v1/system/diagnostics/support"
FILES = {"app.log", "security.log", "audit.log"}


def _emit_failure(source, loggers, request_id):
    stage = GovernedStage(
        name="layer_2_retrieve_context",
        stage_type="reasoning_layer",
        inputs={"prompt": f"{PRIVATE}Prompt", "query": f"{PRIVATE}Query"},
    )
    stage.finish(
        GovernedStageStatus.FAILED,
        outputs={
            "retrieved_text": f"{PRIVATE}Document",
            "provider_body": f"first line\n{PRIVATE}Provider",
            "document_path": rf"C:\Local\{PRIVATE}Filename.txt",
            "authorization": f"Bearer {PRIVATE}Token",
        },
        error_code="PROVIDER_OUTAGE",
    )
    event = present_stage_event(request_id, stage, sequence=1)
    assert event["run_id"] == request_id and event["status"] == "failed"
    assert PRIVATE not in json.dumps(event)
    with source.test_request_context(
        f"/documents/{PRIVATE}Route",
        headers={"X-Correlation-ID": request_id, "User-Agent": f"{PRIVATE}Agent"},
    ):
        source.preprocess_request()
        try:
            try:
                raise OSError(stage.outputs["document_path"])
            except OSError as cause:
                raise RuntimeError(stage.outputs["provider_body"]) from cause
        except RuntimeError:
            for logger in loggers:
                logger.exception(
                    "Provider failed for %s",
                    stage.inputs["prompt"],
                    stack_info=True,
                    extra={
                        "event": "provider.failure",
                        "error_code": event["error_code"],
                        "trace_id": event["run_id"],
                        "details": [stage.inputs, stage.outputs],
                    },
                )


def _rotate_logs(root, style, monkeypatch):
    source = Flask(__name__)
    CorrelationIdMiddleware(source)
    source.config.update(
        LOG_FORMAT=style,
        LOG_FILE=str(root / "app.log"),
        SECURITY_LOG_FILE=str(root / "security.log"),
        AUDIT_LOG_FILE=str(root / "audit.log"),
    )
    # Keep every application handler isolated from pytest and the shared Flask app.
    loggers = {
        name: logging.Logger(name or "app") for name in (None, "security", "audit")
    }
    original = logging.getLogger
    monkeypatch.delenv("LOG_AGGREGATION_HOST", raising=False)
    monkeypatch.setenv("FLASK_ENV", "testing")
    try:
        with monkeypatch.context() as local:
            local.setattr(
                logging,
                "getLogger",
                lambda name=None: loggers.get(name) or original(name),
            )
            configure_structured_logging(source)
        _emit_failure(source, loggers.values(), BEFORE)
        for logger in loggers.values():
            for handler in logger.handlers:
                if isinstance(handler, RotatingFileHandler):
                    handler.doRollover()
        _emit_failure(source, loggers.values(), AFTER)
    finally:
        for logger in loggers.values():
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()


def _copy_after_preview(client, root):
    output = root / "support-bundles"
    # An incident ID found in the copy must come from the logs, not this request.
    headers = {"X-Correlation-ID": EXPORT}
    preview = client.post(f"{SUPPORT}/preview", headers=headers)
    assert preview.status_code == 200 and PRIVATE not in preview.get_data(as_text=True)
    assert not preview.get_json()["archive_created"] and not output.exists()
    receipt = client.post(
        f"{SUPPORT}/export",
        headers=headers,
        json={
            "confirm": True,
            "preview_fingerprint": preview.get_json()["preview_fingerprint"],
        },
    )
    assert receipt.status_code == 201 and PRIVATE not in receipt.get_data(as_text=True)
    artifact = receipt.get_json()
    destination = root / "local-copy"
    destination.mkdir()
    archive = shutil.copy(output / artifact["artifact_name"], destination)
    sidecar = shutil.copy(output / artifact["sidecar_name"], destination)
    digest = hashlib.sha256(Path(archive).read_bytes()).hexdigest()
    assert digest == artifact["sha256"]
    assert (
        Path(sidecar).read_text(encoding="ascii")
        == f"{digest}  {artifact['artifact_name']}\n"
    )
    return archive, {row["path"]: row["sha256"] for row in preview.get_json()["files"]}


@pytest.mark.parametrize("style", ["json", "text"])
def test_rotated_failures_and_local_support_copy_keep_request_identity(
    app, authenticated_client, tmp_path, monkeypatch, capsys, style
):
    logs = tmp_path / "logs"
    _rotate_logs(logs, style, monkeypatch)
    console = capsys.readouterr()
    assert PRIVATE not in console.out + console.err
    assert BEFORE in console.out and AFTER in console.out
    assert "RuntimeError" in console.out and "Traceback" not in console.out
    for name in FILES:
        for suffix, wanted, excluded in ((".1", BEFORE, AFTER), ("", AFTER, BEFORE)):
            content = (logs / (name + suffix)).read_text(encoding="utf-8")
            assert wanted in content and excluded not in content
            assert "RuntimeError" in content and "Traceback" not in content
            assert PRIVATE not in content

    monkeypatch.setattr(app.extensions["dle_runtime"], "runtime_root", tmp_path)
    monkeypatch.setitem(app.config, "LOG_FORMAT", style)
    monkeypatch.setattr(support_bundle, "run_command", lambda *a, **kw: "unavailable")
    monkeypatch.setattr(support_bundle, "resource_snapshot", lambda root, **_kw: {})
    monkeypatch.setattr(support_bundle, "system_snapshot", lambda **_kw: {})
    monkeypatch.setattr(support_bundle, "safe_environment", lambda: {})
    monkeypatch.setattr(support_bundle.socket, "gethostname", lambda: "fixture")
    copied, preview = _copy_after_preview(authenticated_client, tmp_path)
    with zipfile.ZipFile(copied) as archive:
        names = archive.namelist()
        assert set(names) == set(preview) | {"files.json"}
        assert PRIVATE not in str(names)
        assert all(PRIVATE.encode() not in archive.read(name) for name in names)
        diagnostics = json.loads(archive.read("diagnostics.json"))
        assert diagnostics["correlation_id"] == EXPORT
        assert diagnostics["logging"]["format"] == style
        included = {name for name in names if name.startswith("logs/")}
        assert included == {f"logs/{name}" for name in FILES}
        for name in included:
            projected = archive.read(name)
            assert hashlib.sha256(projected).hexdigest() == preview[name]
            if style == "json":
                row = json.loads(projected)
                assert (
                    row["request_id"]
                    == row["correlation_id"]
                    == row["trace_id"]
                    == AFTER
                )
                assert row["error_code"] == "PROVIDER_OUTAGE"
                assert row["exception"] == "RuntimeError"
                assert "details" not in row
            else:
                # Plain text cannot be projected as a complete JSON record.
                assert projected == b""
