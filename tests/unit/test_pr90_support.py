"""Exercise diagnostic boundaries with disposable synthetic data only."""

import hashlib
import io
import json
import logging
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.logging_config import CustomJsonFormatter, _build_formatter
from backend.observability import support_bundle as bundle
from backend.observability.redaction import REDACTED_CONTENT, redact_text, redact_value

MARKER = "PrivateFixtureQ927"
REQUEST = "req-pr90-772"


def _record():
    try:
        raise ValueError(f"{MARKER}\nC:\\Data\\{MARKER}.txt")
    except ValueError:
        record = logging.LogRecord(
            "provider.test",
            logging.ERROR,
            __file__,
            42,
            f"error {MARKER}",
            (),
            sys.exc_info(),
            sinfo=f"stack {MARKER}",
        )
    record.event = "provider.failure"
    record.request_id = REQUEST
    record.error_code = "PROVIDER_UNAVAILABLE"
    record.details = {"reply": [{"retrieved_text": MARKER}, {"fileName": MARKER}]}
    return record


@pytest.mark.parametrize("style", ["json", "text"])
def test_console_and_file_omit_exception_text_without_mutating_original(
    style, tmp_path
):
    record = _record()
    target = tmp_path / "app.log"
    console = io.StringIO()
    for handler in (logging.StreamHandler(console), logging.FileHandler(target)):
        try:
            handler.setFormatter(_build_formatter(style))
            handler.handle(record)
        finally:
            handler.close()
    for rendered in [console.getvalue(), target.read_text()]:
        assert MARKER not in rendered
        assert "Traceback" not in rendered and __file__ not in rendered
        assert REQUEST in rendered and "ValueError" in rendered
        if style == "json":
            data = json.loads(rendered)
            assert data["exception"] == "ValueError"
            assert data["event"] == "provider.failure"
            assert data["error_code"] == "PROVIDER_UNAVAILABLE"
    assert MARKER in str(record.exc_info[1])
    assert record.exc_text is None


def test_formatted_exception_arguments_and_preexisting_extras_are_not_rendered():
    record = logging.LogRecord(
        "test", logging.ERROR, __file__, 1, "error %s", (OSError(MARKER),), None
    )
    output = {"message": MARKER, "stack_trace": MARKER}
    CustomJsonFormatter().add_fields(output, record, {"payload": [MARKER]})
    assert MARKER not in json.dumps(output)
    assert output["exception"] == "OSError"


@pytest.mark.parametrize(
    "label",
    [
        "prompt",
        "response",
        "provider_payload",
        "providerRequestBody",
        "providerBody",
        "document_path",
        "retrieved_text",
        "request-body",
        "user_content",
        "content",
        "messages",
        "private_key",
    ],
)
def test_tagged_content_is_removed_even_when_quoted_escaped_nested_or_multiline(label):
    value = f'first, "{MARKER}";\nsecond {MARKER}'
    nested = {"details": [{label: [{"other": value}]}], "request_id": REQUEST}
    rendered = json.dumps(redact_value(nested))
    assert REQUEST in rendered and MARKER not in rendered
    for raw in [
        json.dumps(nested),
        json.dumps(json.dumps(nested)),
        f"{label}: {value}",
    ]:
        assert MARKER not in redact_text(raw)
        assert MARKER not in bundle.redact_support_text(raw)


def test_unsafe_legacy_records_are_not_exported_at_a_partial_boundary(tmp_path):
    logs, target = tmp_path / "logs", tmp_path / "stage"
    logs.mkdir()
    record = {
        "event": "provider.failure",
        "request_id": REQUEST,
        "message": MARKER,
        "exception": f"Traceback (most recent call last):\n{MARKER}",
        "unknown": MARKER,
        "trace": [{"source": MARKER}],
        "file": MARKER,
        "duration_ms": 12,
    }
    first = (json.dumps(record) + "\n").encode()
    invalid = b'{"event": "malformed", "message":\xff}\n' + MARKER.encode() + b"\n"
    partial = json.dumps(
        {"event": "unfinished", "request_id": MARKER, "text": "x" * 500}
    )
    (logs / "app.log").write_bytes(first + invalid + partial.encode() + b"\n")
    bundle.copy_recent_redacted_logs(
        source_dir=logs,
        target_dir=target,
        max_files=5,
        max_bytes=len(first) + len(invalid) + len(partial) - 10,
    )
    exported = (target / "app.log").read_text()
    assert MARKER not in exported
    assert json.loads(exported) == {
        "event": "provider.failure",
        "request_id": REQUEST,
        "message": REDACTED_CONTENT,
        "exception": "Exception",
        "duration_ms": 12,
    }


@pytest.mark.parametrize("entry", ["logs", "subdirectory", "file"])
@pytest.mark.parametrize("kind", ["symlink", "reparse"])
def test_linked_log_entries_are_excluded_before_open(
    tmp_path, monkeypatch, entry, kind
):
    # Simulate lstat so Windows CI requires no symlink creation privilege.
    logs = tmp_path / "logs"
    directory = logs / "nested"
    directory.mkdir(parents=True)
    path = directory / "app.log"
    path.write_text(json.dumps({"request_id": REQUEST}) + "\n")
    linked = {"logs": logs, "subdirectory": directory, "file": path}[entry]
    real_lstat = Path.lstat
    real_open = Path.open

    def lstat(candidate):
        if candidate != linked:
            return real_lstat(candidate)
        if kind == "symlink":
            return SimpleNamespace(st_mode=stat.S_IFLNK)
        return SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)

    def checked_open(candidate, *args, **kwargs):
        assert candidate != path
        return real_open(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(Path, "open", checked_open)
    bundle.copy_recent_redacted_logs(
        source_dir=logs, target_dir=tmp_path / "stage", max_files=10, max_bytes=4096
    )
    assert not list((tmp_path / "stage").rglob("*"))


def test_preview_and_export_share_sanitized_records_and_neutral_filenames(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(bundle, "run_command", lambda *a, **kw: "unavailable")
    logs = tmp_path / "logs"
    logs.mkdir()
    record = _record()
    original = (CustomJsonFormatter().format(record) + "\n").encode()
    (logs / "app.log").write_bytes(original)
    (logs / f"{MARKER}.jsonl").write_bytes(original)
    (logs / "app.log.1").write_text(MARKER)
    (logs / "security.log").write_text(f"{MARKER}\n")
    diagnostics = {
        "request_id": REQUEST,
        "checks": [{"response_body": MARKER}, {"path": f"C:\\Root\\{MARKER}.txt"}],
        "exception": f"ValueError: {MARKER}",
        "traceback": MARKER,
    }
    builder = bundle.SupportBundleBuilder(tmp_path)
    preview = builder.preview(diagnostics=diagnostics)
    result = builder.export(tmp_path / "output", diagnostics=diagnostics)
    assert MARKER not in json.dumps(preview)
    assert MARKER not in json.dumps(result)
    with zipfile.ZipFile(result["archive_path"]) as archive:
        names = archive.namelist()
        assert "logs/app.log" in names
        assert all(MARKER not in name for name in names)
        assert all(MARKER.encode() not in archive.read(name) for name in names)
        assert json.loads(archive.read("diagnostics.json"))["request_id"] == REQUEST
        assert json.loads(archive.read("logs/app.log"))["request_id"] == REQUEST
        inventory = {
            item["path"]: item for item in json.loads(archive.read("files.json"))
        }
        for item in preview["files"]:
            name = item["path"]
            assert name in inventory
            if name.startswith("logs/") or name == "diagnostics.json":
                assert item["sha256"] == hashlib.sha256(archive.read(name)).hexdigest()
    assert (logs / "app.log").read_bytes() == original
    assert (logs / "security.log").read_text() == f"{MARKER}\n"


def test_optional_precheck_preserves_only_summary_and_no_local_db_paths(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(bundle, "run_command", lambda *a, **kw: "unavailable")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///C:/Data/{MARKER}.db")
    builder = bundle.SupportBundleBuilder(tmp_path)
    summary = "Checks run: 5\nBlockers: 0\nAction items: 2\nWarnings: 1"
    monkeypatch.setattr(
        builder,
        "_runtime_precheck_output",
        lambda **_kw: f"[WARN] {MARKER}\nSummary\n-------\n{summary}\n[INFO] {MARKER}",
    )
    result = builder.export(
        tmp_path / "output",
        options=bundle.SupportBundleOptions(include_runtime_precheck=True),
    )
    with zipfile.ZipFile(result["archive_path"]) as archive:
        assert archive.read("runtime_precheck.txt").decode() == summary
        assert all(
            MARKER.encode() not in archive.read(name) for name in archive.namelist()
        )


def test_oversized_and_malformed_probe_payloads_are_not_copied(monkeypatch):
    for content in (
        ('{"prompt": "' + MARKER).encode(),
        (MARKER * 3000).encode(),
    ):
        monkeypatch.setattr(
            bundle,
            "local_http_get",
            lambda *a, _content=content, **kw: SimpleNamespace(
                content=_content, status_code=200, headers={}
            ),
        )
        result = bundle.probe_http_endpoint("http://127.0.0.1:5000/health")
        assert result["body_preview"] == REDACTED_CONTENT
