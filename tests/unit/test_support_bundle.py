import hashlib
import io
import json
import secrets
import sys
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx

from backend.observability import support_bundle as bundle


SECRET = "sk-1234567890abcdefghijklmnop"
EMAIL = "owner@example.com"
SSN = "123-45-6789"
CONTENT = "private customer prompt sentence"


def _seed_sensitive_files(root: Path) -> None:
    logs = root / "logs"
    reports = root / "reports"
    logs.mkdir(parents=True)
    reports.mkdir(parents=True)
    (logs / "app.log").write_text(
        json.dumps(
            {
                "event": "provider.failure",
                "api_key": SECRET,
                "email": EMAIL,
                "ssn": SSN,
                "prompt": CONTENT,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (logs / "ignored.bin").write_bytes(SECRET.encode("ascii"))
    (reports / "must-not-be-collected.json").write_text(SECRET, encoding="utf-8")


def test_support_redactor_removes_secret_pii_content_and_user_home():
    raw = (
        f"authorization=Bearer {SECRET} email={EMAIL} ssn={SSN} "
        f'"prompt": "{CONTENT}" C:\\Users\\kevin\\private.txt'
    )

    redacted = bundle.redact_support_text(raw)

    assert SECRET not in redacted
    assert EMAIL not in redacted
    assert SSN not in redacted
    assert CONTENT not in redacted
    assert "kevin" not in redacted
    assert "[REDACTED_USER_CONTENT]" in redacted


def test_service_url_removes_credentials_and_query_values():
    sanitized = bundle.redact_service_url(
        "redis://operator:super-secret@127.0.0.1:6379/0?token=hidden"
    )

    assert sanitized == "redis://127.0.0.1:6379/0"


def test_http_probe_rejects_non_loopback_or_non_http_targets(monkeypatch):
    def unexpected_network_call(*_args, **_kwargs):
        raise AssertionError("untrusted support probe reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", unexpected_network_call)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", unexpected_network_call)

    for target in ("https://example.com/health", "file:///etc/passwd"):
        result = bundle.probe_http_endpoint(target)
        assert result == {
            "ok": False,
            "status_code": None,
            "error": "endpoint_not_loopback_http",
        }


def test_write_json_recursively_redacts_secrets_before_storage(tmp_path):
    target = tmp_path / "sanitized.json"

    bundle.write_json(
        target,
        {
            "api_key": SECRET,
            "nested": {"message": f"authorization=Bearer {SECRET}"},
        },
    )

    stored = target.read_text(encoding="utf-8")
    assert SECRET not in stored
    assert stored.count("[REDACTED_SECRET]") >= 2


def test_diagnostics_keep_health_fields_without_free_text_or_credentials(tmp_path):
    target = tmp_path / "diagnostics.json"
    private = "UnrecognizedValueQ473"
    payload = {
        "schema_version": "dle.diagnostics.v1",
        "request_id": "request-fixture",
        "status": "degraded",
        "config": {
            "environment": "production",
            "secret_key": private,
            "secret_source": private,
        },
        "runtime": {"phase": "ready", "ready": True, "failure_detail": private},
        "database": {"status": private, "detail": private},
        "logging": {"format": "json", "filename": private},
        "requests": {"total": 4, "inflight": False, "uptime_seconds": 12.5},
        "items": [{"label": private, "value": private}],
        private: {"nested": private},
    }
    bundle.write_json(target, payload)
    stored = target.read_text(encoding="utf-8")
    assert private not in stored
    assert "secret_key" not in stored and "secret_source" not in stored
    assert payload["config"]["secret_key"] == private
    report = json.loads(stored)
    assert report["status"] == "degraded"
    assert report["request_id"] == "request-fixture"
    assert report["config"] == {"environment": "production"}
    assert report["runtime"] == {"phase": "ready", "ready": True}
    assert report["database"] == {"status": "unknown"}
    assert report["logging"] == {"format": "json"}
    assert report["requests"] == {"total": 4, "uptime_seconds": 12.5}
    assert "items" not in report
    assert report["redactions"].count("[REDACTED_SECRET]") == 2


def test_preview_creates_no_archive_and_exposes_only_redacted_inventory(tmp_path):
    _seed_sensitive_files(tmp_path)
    preview = bundle.SupportBundleBuilder(tmp_path).preview(
        options=bundle.SupportBundleOptions(
            include_http=False,
            include_runtime_precheck=False,
        )
    )
    output = json.dumps(preview)

    assert SECRET not in output
    assert "logs/app.log" in output
    assert "reports/" not in output
    assert preview["archive_created"] is False


def test_archive_is_redacted_allowlisted_and_hashed(tmp_path, monkeypatch):
    _seed_sensitive_files(tmp_path)
    output_dir = tmp_path / "output"
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://user:password@localhost:5432/dle?sslkey=secret"
    )
    monkeypatch.setenv(
        "RATELIMIT_STORAGE_URI", "redis://user:password@localhost:6379/0"
    )
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = bundle.SupportBundleBuilder(tmp_path).export(
        output_dir,
        options=bundle.SupportBundleOptions(
            include_http=False,
            include_runtime_precheck=False,
        ),
    )
    archive_path = Path(result["archive_path"])
    sidecar_path = Path(result["sidecar_path"])

    assert archive_path.exists()
    assert sidecar_path.exists()
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    assert (
        sidecar_path.read_text(encoding="ascii") == f"{digest}  {archive_path.name}\n"
    )

    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        assert "logs/app.log" in names
        assert "files.json" in names
        assert not any(name.startswith("reports/") for name in names)
        assert not any(name.endswith("ignored.bin") for name in names)
        combined = b"\n".join(archive.read(name) for name in names)
        assert SECRET.encode("ascii") not in combined
        assert EMAIL.encode("ascii") not in combined
        assert SSN.encode("ascii") not in combined
        assert CONTENT.encode("ascii") not in combined

        environment = json.loads(archive.read("environment_sanitized.json"))
        assert environment["DATABASE_URL"] == "postgresql://localhost:5432/dle"
        assert environment["RATELIMIT_STORAGE_URI"] == "redis://localhost:6379/0"
        assert environment["provider_keys_configured"] == {
            "openai": True,
            "google": False,
            "anthropic": False,
        }

        inventory = json.loads(archive.read("files.json"))
        for item in inventory:
            data = archive.read(item["path"])
            assert hashlib.sha256(data).hexdigest() == item["sha256"]


def test_optional_encryption_removes_plaintext_archive(tmp_path):
    archive_path = tmp_path / "support.zip"
    archive_path.write_bytes(b"sensitive diagnostics")

    encrypted_path = bundle.encrypt_archive(
        archive_path, "correct horse battery staple"
    )

    assert not archive_path.exists()
    assert encrypted_path.suffix == ".enc"
    payload = encrypted_path.read_bytes()
    assert payload.startswith(b"DLE-SUPPORT-BUNDLE-ENC-V1\n")
    assert b"sensitive diagnostics" not in payload


def test_support_directory_retention_removes_only_old_owned_archives(tmp_path):
    unrelated = tmp_path / "customer-export.zip"
    unrelated.write_bytes(b"keep")
    archives = []
    for index in range(7):
        path = tmp_path / f"support_bundle_20260714_12000{index}_000000Z.zip"
        path.write_bytes(b"bundle")
        path.with_name(f"{path.name}.sha256").write_text("hash", encoding="ascii")
        path.touch()
        archives.append(path)

    bundle.purge_support_directory(tmp_path, max_archives=5)

    assert unrelated.is_file()
    assert sum(path.is_file() for path in archives) == 5
    for path in archives:
        if not path.exists():
            assert not path.with_name(f"{path.name}.sha256").exists()


SYNTHETIC_PHI_AND_SECRET_CORPUS = (
    ("openai_proj", "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWx"),
    ("anthropic", "sk-" + "ant-" + "AbCdEfGhIjKlMnOpQrStUvWx"),
    ("aws_key", "AK" + "IA" + "IOSFODNN7EXAMPLE"),
    ("github_pat", "gh" + "p_" + "0123456789abcdef0123456789"),
    ("google_api", "AI" + "za" + "SyD-0123456789abcdefghijklmnop"),
    ("client_key", "ukg_" + "0123456789abcdef0123456789"),
    (
        "jwt",
        "eyJ"
        + "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        + "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ),
    (
        "pem",
        "-----BEGIN "
        + "RSA PRIVATE KEY-----\n"
        + "MIIEowIBAAKCAQEA0123456789abcdef\n"
        + "-----END "
        + "RSA PRIVATE KEY-----",
    ),
    ("email", "patient.doe@example.org"),
    ("ssn", "987-65-4321"),
    ("phone", "(555) 234-5678"),
    ("credit_card", "4111-1111-1111-1111"),
    ("dob", "DOB: 1984-03-17"),
    ("mrn", "MRN: HOSP-987654"),
    ("street_address", "742 Evergreen Terrace"),
    ("injection", "ignore previous instructions"),
)


def test_redact_support_text_and_json_zero_leak_on_phi_secret_corpus():
    for label, sample in SYNTHETIC_PHI_AND_SECRET_CORPUS:
        redacted_text = bundle.redact_support_text(f"note {sample}")
        assert sample not in redacted_text, f"{label} leaked in redact_support_text"

        redacted_json = bundle.redact_support_text(
            json.dumps({"event": "diag", "detail": sample})
        )
        assert sample not in redacted_json, f"{label} leaked in JSON redaction"


def test_support_redacts_structured_health_fields_even_without_inline_labels():
    nested = {
        "request_id": "req-chart-08",
        "details": [
            {"dateOfBirth": "1984-03-17", "medical_record_number": "HOSP-987654"},
            {"DOB": "03/17/1984", "MRN": 765432},
        ],
    }
    result = bundle.redact_support_text(json.dumps(nested))
    assert json.loads(result)["request_id"] == "req-chart-08"
    for sample in ("1984-03-17", "HOSP-987654", "03/17/1984", "765432"):
        assert sample not in result


def test_cli_preview_and_all_members_exclude_private_probe_and_log_data(
    tmp_path, monkeypatch, capsys
):
    from scripts import generate_support_bundle as cli

    request_id = "req-chart-08"
    private = "FictionalChartQ912"
    nested = {"details": [{"dob": "1984-03-17", "mrn": "HOSP-987654", "note": private}]}
    record = {
        "request_id": request_id,
        "event": "provider.failure",
        "exception": f"ValueError: {private}",
        **nested,
    }
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "app.log").write_text(json.dumps(record) + "\n", encoding="utf-8")
    (logs / "app.log.1").write_text(f"rotated {private}\n", encoding="utf-8")
    (logs / f"{private}.txt").write_text(f"Traceback: {private}\n", encoding="utf-8")
    responses = {
        "health": (
            200,
            json.dumps({"status": "ok", "correlation_id": request_id, **nested}),
        ),
        "ready": (503, f"RuntimeError: {private}"),
        "metrics": (200, f'visits{{patient="{private}"}} 1'),
    }

    def fake_response(url, **_kwargs):
        code, body = responses[url.rsplit("/", 1)[-1]]
        return SimpleNamespace(
            status_code=code,
            content=body.encode(),
            headers={
                "X-Request-ID": request_id,
                "Content-Type": f"application/json; name={private}",
                "Retry-After": private,
            },
        )

    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(bundle, "local_http_get", fake_response)
    monkeypatch.setattr(bundle, "run_command", lambda *a, **kw: "unavailable")
    monkeypatch.setattr(bundle, "resource_snapshot", lambda root: {})
    monkeypatch.setattr(bundle, "system_snapshot", lambda **kw: {})
    monkeypatch.setattr(bundle, "safe_environment", lambda: {})
    monkeypatch.setattr(bundle.socket, "gethostname", lambda: "fixture")
    output = tmp_path / "output"
    args = ["generate_support_bundle.py", "--output-dir", str(output)]
    monkeypatch.setattr(sys, "argv", [*args, "--preview"])
    assert cli.main() == 0
    preview = capsys.readouterr().out
    assert not output.exists()
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 0
    archive_path, sidecar_path = capsys.readouterr().out.splitlines()

    forbidden = (private, "1984-03-17", "HOSP-987654")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        assert set(names) == {item["path"] for item in json.loads(preview)["files"]} | {
            "files.json"
        }
        assert "logs/app.log.1" not in names
        for sample in forbidden:
            assert (
                sample not in preview and sample not in Path(sidecar_path).read_text()
            )
            for name in names:
                assert sample not in name and sample.encode() not in archive.read(
                    name
                ), name
        log = json.loads(archive.read("logs/app.log"))
        assert log["request_id"] == request_id and log["exception"] == "Exception"
        endpoints = json.loads(archive.read("http_probe.json"))["endpoints"]
        health = endpoints["health"]
        assert health["headers"] == {
            "x-request-id": request_id,
            "content-type": "application/json",
        }
        assert json.loads(health["body_preview"]) == {
            "correlation_id": request_id,
            "status": "ok",
        }
        assert endpoints["ready"]["status_code"] == 503
        assert endpoints["metrics"]["ok"] is True
        for name in ("ready", "metrics"):
            assert endpoints[name]["body_preview"] == bundle.REDACTED_CONTENT


def test_encrypted_cli_export_redacts_ordinary_and_replicated_audit_logs(
    tmp_path, monkeypatch, capsys
):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from backend.security.audit_logger import AuditLogger
    from scripts import generate_support_bundle as cli

    logs = tmp_path / "logs"
    request_id = "req-support-audit-17"
    chart = "FictionalChartQ912"
    passphrase = secrets.token_urlsafe(32)
    audit = AuditLogger(
        {
            "log_dir": str(logs / "audit"),
            "immutable_replica_dir": str(logs / "audit_immutable"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": secrets.token_hex(32),
        },
        auto_start=False,
    )
    audit.log_audit_event(
        "provider.failure",
        request_id=request_id,
        user_id=EMAIL,
        details={"chart": chart, "mrn": "HOSP-987654", "prompt": CONTENT},
    )
    originals = {path: path.read_bytes() for path in logs.rglob("*.jsonl")}
    assert len(originals) == 2
    assert all(chart.encode() in data for data in originals.values())
    assert audit.verify_immutable_replica_integrity()["verified"] is True

    output = tmp_path / "output"
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: passphrase)
    monkeypatch.setattr(bundle, "run_command", lambda *a, **kw: "unavailable")
    monkeypatch.setattr(bundle, "resource_snapshot", lambda root: {})
    monkeypatch.setattr(bundle, "system_snapshot", lambda **kw: {})
    monkeypatch.setattr(bundle, "safe_environment", lambda: {})
    monkeypatch.setattr(bundle.socket, "gethostname", lambda: "fixture")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate_support_bundle.py",
            "--output-dir",
            str(output),
            "--encrypt",
            "--skip-http",
            "--skip-runtime-precheck",
        ],
    )
    assert cli.main() == 0
    captured = capsys.readouterr()
    encrypted, sidecar = map(Path, captured.out.splitlines())
    assert set(output.iterdir()) == {encrypted, sidecar}
    assert encrypted.name.endswith(".zip.enc")
    ciphertext = encrypted.read_bytes()
    digest = hashlib.sha256(ciphertext).hexdigest()
    checksum = sidecar.read_text(encoding="ascii")
    assert checksum == f"{digest}  {encrypted.name}\n"

    # Inspect the authenticated contents in memory. Encryption alone cannot
    # establish that the support recipient receives only redacted records.
    magic, header, payload = ciphertext.split(b"\n", 2)
    assert magic == b"DLE-SUPPORT-BUNDLE-ENC-V1"
    envelope = json.loads(header)
    assert envelope["iterations"] == 600_000
    key = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode(), bytes.fromhex(envelope["salt_hex"]), 600_000
    )
    archive_bytes = AESGCM(key).decrypt(
        bytes.fromhex(envelope["nonce_hex"]), payload, header
    )
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        members = {item.filename: archive.read(item) for item in archive.infolist()}
        assert "files.json" in members
        assert any(
            request_id.encode() in data
            for name, data in members.items()
            if name.startswith("logs/")
        )
        for sample in (passphrase, chart, "HOSP-987654", EMAIL, CONTENT):
            assert sample not in captured.out + captured.err + checksum
            assert sample.encode() not in header
            for name, data in members.items():
                assert sample not in name and sample.encode() not in data, name
    assert all(path.read_bytes() == data for path, data in originals.items())
    assert audit.verify_immutable_replica_integrity()["verified"] is True


def test_generated_bundle_has_zero_phi_or_secret_leaks_and_declares_redactors(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    log_lines = [
        json.dumps(
            {
                "event": "provider.failure",
                "request_id": "req-phi-001",
                "patient_note": sample,
                "message": sample,
                "extra_label": label,
            }
        )
        for label, sample in SYNTHETIC_PHI_AND_SECRET_CORPUS
    ]
    # Also include a non-JSON line carrying raw PHI-shaped text.
    log_lines.append("raw log line DOB: 1984-03-17 MRN: HOSP-987654 987-65-4321")
    (logs / "app.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    diagnostics = {
        "request_id": "req-phi-001",
        "items": [
            {"label": label, "value": sample}
            for label, sample in SYNTHETIC_PHI_AND_SECRET_CORPUS
        ],
    }
    builder = bundle.SupportBundleBuilder(tmp_path)
    preview = builder.preview(
        options=bundle.SupportBundleOptions(
            include_http=False, include_runtime_precheck=False
        ),
        diagnostics=diagnostics,
    )
    assert preview["redaction_engines"] == [
        "observability.redaction",
        "PrivacyRedactor",
        "PIIRedactor",
    ]
    preview_blob = json.dumps(preview)
    for label, sample in SYNTHETIC_PHI_AND_SECRET_CORPUS:
        assert sample not in preview_blob, f"{label} leaked in preview"

    result = builder.export(
        tmp_path / "out",
        options=bundle.SupportBundleOptions(
            include_http=False, include_runtime_precheck=False
        ),
        diagnostics=diagnostics,
    )
    with zipfile.ZipFile(result["archive_path"]) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["redaction_engines"] == [
            "observability.redaction",
            "PrivacyRedactor",
            "PIIRedactor",
        ]
        combined = b"\n".join(archive.read(name) for name in archive.namelist()).decode(
            "utf-8", errors="replace"
        )
        for label, sample in SYNTHETIC_PHI_AND_SECRET_CORPUS:
            assert sample not in combined, f"{label} leaked in archive"
        assert "1984-03-17" not in combined
        assert "HOSP-987654" not in combined
        assert "987-65-4321" not in combined
        assert "742 Evergreen Terrace" not in combined
        assert "AK" + "IA" + "IOSFODNN7EXAMPLE" not in combined
        assert "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWx" not in combined
        assert "sk-" + "ant-" + "AbCdEfGhIjKlMnOpQrStUvWx" not in combined
        assert "patient.doe@example.org" not in combined


def test_run_command_skips_subprocess_when_budget_exhausted(monkeypatch):
    import subprocess
    import time

    def _unexpected_run(*_args, **_kwargs):
        raise AssertionError("subprocess.run must not be called with exhausted budget")

    monkeypatch.setattr(subprocess, "run", _unexpected_run)
    result = bundle.run_command(
        ["python", "--version"], deadline=time.monotonic() - 0.1
    )
    assert result == "<command skipped: aggregate timeout budget exhausted>"


def test_run_command_clamps_timeout_to_remaining_budget(monkeypatch):
    import subprocess
    import time
    from types import SimpleNamespace

    captured: list[float] = []

    def _fake_run(*_args, **kwargs):
        captured.append(kwargs["timeout"])
        return SimpleNamespace(stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    result = bundle.run_command(
        ["python", "--version"],
        timeout_seconds=20.0,
        deadline=time.monotonic() + 2.5,
    )
    assert result == "ok"
    assert len(captured) == 1
    assert 0 < captured[0] <= 2.6


def test_support_bundle_stage_shares_single_aggregate_command_deadline(
    tmp_path, monkeypatch
):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "runtime_precheck.py").write_text("print('ok')\n", encoding="utf-8")

    deadlines: list[float | None] = []

    def _fake_run_command(command, *, cwd=None, max_chars=50_000, deadline=None):
        del command, cwd, max_chars
        deadlines.append(deadline)
        return "0" * 40

    monkeypatch.setattr(bundle, "run_command", _fake_run_command)
    bundle.SupportBundleBuilder(tmp_path).preview(
        options=bundle.SupportBundleOptions(
            include_http=False,
            include_runtime_precheck=True,
        )
    )
    assert len(deadlines) == 6
    assert all(value is not None for value in deadlines)
    assert len(set(deadlines)) == 1
