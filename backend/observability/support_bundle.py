"""Previewable, redacted, hashed local support-bundle generation."""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from backend.product_version import PRODUCT_VERSION
from core.security.egress_guard import GuardedHTTPError, local_http_get

from backend.dataset_exporter.privacy_redactor import PrivacyRedactor
from backend.observability.redaction import (
    REDACTED_CONTENT,
    exception_type,
    redact_text,
    redact_value,
)
from backend.security.pii_redaction import pii_redactor

REDACTION_ENGINES = (
    "observability.redaction",
    "PrivacyRedactor",
    "PIIRedactor",
)

SUPPORT_BUNDLE_SCHEMA = "dle.support-bundle.v1"
DEFAULT_COMMAND_TIMEOUT_SECONDS = 20.0
DEFAULT_BUNDLE_COMMAND_BUDGET_SECONDS = 30.0
SAFE_ENV_KEYS = (
    "FLASK_ENV",
    "PORT",
    "BACKEND_PORT",
    "FRONTEND_PORT",
    "DATABASE_URL",
    "SESSION_COOKIE_SECURE",
    "SESSION_COOKIE_SAMESITE",
    "RATELIMIT_STORAGE_URI",
    "LLM_PROVIDER_TIMEOUT_SECONDS",
    "LLM_PROVIDER_MAX_RETRIES",
    "SENTRY_DSN",
    "SENTRY_TRACES_SAMPLE_RATE",
    "SENTRY_PROFILES_SAMPLE_RATE",
    "DLE_EXTERNAL_TELEMETRY_ENABLED",
)
URL_ENV_KEYS = {"DATABASE_URL", "RATELIMIT_STORAGE_URI"}
SAFE_HTTP_HEADERS = {
    "content-type",
    "retry-after",
    "x-correlation-id",
    "x-request-id",
    "x-crash-id",
}
SAFE_LOG_SUFFIXES = {".log", ".jsonl", ".txt"}
DEFAULT_ENDPOINTS = (
    ("health", "http://127.0.0.1:5000/health"),
    ("ready", "http://127.0.0.1:5000/ready"),
    ("metrics", "http://127.0.0.1:5000/metrics"),
)
# Only product-owned names belong in the preview, ZIP and inventory. Preserve
# useful correlation metadata while excluding arbitrary text and event extras.
_KNOWN_LOG_NAMES = {"app.log", "security.log", "audit.log", "ukg_system.log"}
_LOG_METADATA = {
    "schema_version",
    "timestamp",
    "severity",
    "level",
    "service",
    "component",
    "event",
    "environment",
    "redaction_classification",
    "method",
    "error_code",
    "request_id",
    "correlation_id",
    "trace_id",
    "state_transition",
}
_LOG_LABEL = re.compile(r"[A-Za-z0-9_.:+-]{1,128}")
_HEALTH_FIELD = re.compile(
    r"(?:patient[_ -]?)?(?:dob|date[_ -]?of[_ -]?birth|birth[_ -]?date|"
    r"mrn|medical[_ -]?record(?:[_ -]?(?:number|no|id))?)",
    re.IGNORECASE,
)
_PROBE_STATUSES = ("ok", "healthy", "ready", "not_ready", "degraded", "error")


@dataclass(frozen=True)
class SupportBundleOptions:
    """Bounded inputs for preview/export."""

    max_log_bytes: int = 2_000_000
    max_log_files: int = 10
    include_http: bool = False
    include_runtime_precheck: bool = False

    def validate(self) -> None:
        if self.max_log_bytes < 1:
            raise ValueError("max_log_bytes_must_be_positive")
        if self.max_log_files < 0:
            raise ValueError("max_log_files_must_be_non_negative")
        if self.max_log_bytes > 10_000_000:
            raise ValueError("max_log_bytes_exceeds_support_limit")
        if self.max_log_files > 50:
            raise ValueError("max_log_files_exceeds_support_limit")


class SupportBundleBuilder:
    """Build the exact same staged contract for preview and export."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def preview(
        self,
        *,
        options: SupportBundleOptions | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        active_options = options or SupportBundleOptions()
        active_options.validate()
        with tempfile.TemporaryDirectory(prefix="dle_support_preview_") as tmp_dir:
            bundle_root = Path(tmp_dir) / "support_bundle"
            files = self._stage(bundle_root, active_options, diagnostics=diagnostics)
            return {
                "schema_version": SUPPORT_BUNDLE_SCHEMA,
                "mode": "preview",
                "archive_created": False,
                "content_policy": "redacted_diagnostics_only",
                "redaction_engines": list(REDACTION_ENGINES),
                "user_content_included": False,
                "files": files,
            }

    def export(
        self,
        output_dir: str | Path,
        *,
        options: SupportBundleOptions | None = None,
        diagnostics: dict[str, Any] | None = None,
        encryption_passphrase: str | None = None,
    ) -> dict[str, Any]:
        active_options = options or SupportBundleOptions()
        active_options.validate()
        destination = Path(output_dir).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        purge_support_directory(destination)
        timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%fZ")
        archive_path = destination / f"support_bundle_{timestamp}.zip"

        with tempfile.TemporaryDirectory(prefix="dle_support_bundle_") as tmp_dir:
            bundle_root = Path(tmp_dir) / "support_bundle"
            files = self._stage(bundle_root, active_options, diagnostics=diagnostics)
            with zipfile.ZipFile(
                archive_path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as bundle_zip:
                for file_path in sorted(
                    path for path in bundle_root.rglob("*") if path.is_file()
                ):
                    bundle_zip.write(file_path, file_path.relative_to(bundle_root))

        final_path = archive_path
        encrypted = False
        if encryption_passphrase is not None:
            if len(encryption_passphrase) < 12:
                archive_path.unlink(missing_ok=True)
                raise ValueError("support_bundle_passphrase_too_short")
            final_path = encrypt_archive(archive_path, encryption_passphrase)
            encrypted = True

        digest = sha256_file(final_path)
        sidecar = final_path.with_name(f"{final_path.name}.sha256")
        sidecar.write_text(f"{digest}  {final_path.name}\n", encoding="ascii")
        purge_support_directory(destination)
        return {
            "schema_version": SUPPORT_BUNDLE_SCHEMA,
            "archive_path": str(final_path),
            "sidecar_path": str(sidecar),
            "sha256": digest,
            "size_bytes": final_path.stat().st_size,
            "encrypted": encrypted,
            "files": files,
        }

    def _stage(
        self,
        bundle_root: Path,
        options: SupportBundleOptions,
        *,
        diagnostics: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        bundle_root.mkdir(parents=True, exist_ok=True)
        command_deadline = time.monotonic() + DEFAULT_BUNDLE_COMMAND_BUDGET_SECONDS
        _write_snapshot(bundle_root / "manifest.json", self._build_manifest())
        _write_snapshot(bundle_root / "environment_sanitized.json", safe_environment())
        _write_snapshot(
            bundle_root / "source_snapshot.json",
            self._source_snapshot(deadline=command_deadline),
        )
        _write_snapshot(
            bundle_root / "system_snapshot.json",
            system_snapshot(deadline=command_deadline),
        )
        _write_snapshot(
            bundle_root / "resource_snapshot.json", resource_snapshot(self.root)
        )
        if diagnostics is not None:
            write_json(bundle_root / "diagnostics.json", diagnostics)
        if options.include_runtime_precheck:
            (bundle_root / "runtime_precheck.txt").write_text(
                _precheck_summary(
                    self._runtime_precheck_output(deadline=command_deadline)
                ),
                encoding="utf-8",
                newline="\n",
            )
        if options.include_http:
            _write_snapshot(bundle_root / "http_probe.json", http_probe_snapshot())
        copy_recent_redacted_logs(
            source_dir=self.root / "logs",
            target_dir=bundle_root / "logs",
            max_files=options.max_log_files,
            max_bytes=options.max_log_bytes,
        )
        return write_file_inventory(bundle_root)

    def _build_manifest(self) -> dict[str, Any]:
        return {
            "schema_version": SUPPORT_BUNDLE_SCHEMA,
            "generated_at": datetime.now(UTC).isoformat(),
            "device_id_hash": hashlib.sha256(
                socket.gethostname().encode("utf-8")
            ).hexdigest()[:16],
            "product_version": PRODUCT_VERSION,
            "content_policy": "redacted_diagnostics_only",
            "redaction_engines": list(REDACTION_ENGINES),
            "user_content_included": False,
            "external_telemetry_required": False,
        }

    def _source_snapshot(self, *, deadline: float | None = None) -> dict[str, Any]:
        active_deadline = (
            time.monotonic() + DEFAULT_BUNDLE_COMMAND_BUDGET_SECONDS
            if deadline is None
            else deadline
        )
        commit = run_command(
            ["git", "rev-parse", "HEAD"], cwd=self.root, deadline=active_deadline
        ).strip()
        dirty_probe = run_command(
            ["git", "status", "--porcelain"], cwd=self.root, deadline=active_deadline
        ).strip()
        return {
            "commit": commit
            if re.fullmatch(r"[0-9a-f]{40}", commit)
            else "unavailable",
            "working_tree_dirty": dirty_probe not in {"", "<no output>"},
        }

    def _runtime_precheck_output(self, *, deadline: float | None = None) -> str:
        script_path = self.root / "scripts" / "runtime_precheck.py"
        if not script_path.is_file():
            return "runtime precheck is unavailable in this installation"
        return run_command(
            [
                sys.executable,
                str(script_path),
                "--skip-ports",
                "--allow-env-from-process",
            ],
            cwd=self.root,
            max_chars=120_000,
            deadline=deadline,
        )


def _precheck_summary(output: str) -> str:
    """Keep the command's numeric summary without free-form paths or findings."""
    if output == "runtime precheck is unavailable in this installation":
        return output
    summary = re.search(
        r"(?m)^Summary\r?\n-+\r?\n"
        r"(Checks run: \d+\r?\nBlockers: \d+\r?\nAction items: \d+\r?\nWarnings: \d+)\r?$",
        output,
    )
    return summary[1].replace("\r\n", "\n") if summary else REDACTED_CONTENT


def safe_environment() -> dict[str, Any]:
    safe_env: dict[str, Any] = {}
    for key in SAFE_ENV_KEYS:
        value = os.environ.get(key)
        if value is None:
            continue
        if key in URL_ENV_KEYS:
            safe_env[key] = redact_service_url(value)
        elif key == "SENTRY_DSN":
            safe_env[key] = "***configured***" if value.strip() else ""
        else:
            safe_env[key] = value
    safe_env["provider_keys_configured"] = {
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "google": bool(
            os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
        ),
        "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")),
    }
    return safe_env


def redact_service_url(service_url: str) -> str:
    try:
        parsed = urlsplit(service_url)
        if not parsed.scheme or parsed.scheme.split("+")[0] in {"sqlite", "file"}:
            return "***configured***" if service_url.strip() else ""
        host = parsed.hostname or "local"
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return urlunsplit((parsed.scheme, host, parsed.path, "", ""))
    except ValueError:
        return "***redacted***"


def system_snapshot(*, deadline: float | None = None) -> dict[str, Any]:
    active_deadline = (
        time.monotonic() + DEFAULT_BUNDLE_COMMAND_BUDGET_SECONDS
        if deadline is None
        else deadline
    )
    return {
        "platform_system": platform.system(),
        "platform_release": platform.release(),
        "machine": platform.machine(),
        "python": run_command([sys.executable, "--version"], deadline=active_deadline),
        "node": run_command(["node", "--version"], deadline=active_deadline),
        "npm": run_command(["npm", "--version"], deadline=active_deadline),
    }


def resource_snapshot(root: Path) -> dict[str, Any]:
    disk = shutil.disk_usage(root)
    snapshot: dict[str, Any] = {
        "cpu_count": os.cpu_count(),
        "disk_total_bytes": disk.total,
        "disk_free_bytes": disk.free,
    }
    try:
        import psutil

        memory = psutil.virtual_memory()
        process = psutil.Process()
        snapshot.update(
            {
                "memory_total_bytes": int(memory.total),
                "memory_available_bytes": int(memory.available),
                "process_rss_bytes": int(process.memory_info().rss),
                "process_thread_count": int(process.num_threads()),
            }
        )
    except Exception:  # noqa: BLE001
        snapshot["extended_metrics"] = "unavailable"
    return snapshot


def http_probe_snapshot() -> dict[str, Any]:
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "endpoints": {
            name: probe_http_endpoint(url) for name, url in DEFAULT_ENDPOINTS
        },
    }


def _probe_body_preview(content: bytes) -> str:
    """Keep public health state and correlation, never free text or metric labels."""
    if len(content) > 20_000:
        return REDACTED_CONTENT
    text = content.decode("utf-8", errors="replace").strip()
    if text in _PROBE_STATUSES:
        return text
    if not text.startswith("{"):
        return REDACTED_CONTENT
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return REDACTED_CONTENT
    summary = _correlation_fields(data)
    if data.get("status") in _PROBE_STATUSES:
        summary["status"] = data["status"]
    return json.dumps(_redact_support_value(summary)) if summary else REDACTED_CONTENT


def probe_http_endpoint(url: str, timeout_seconds: int = 5) -> dict[str, Any]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
    ):
        return {
            "ok": False,
            "status_code": None,
            "error": "endpoint_not_loopback_http",
        }
    try:
        response = local_http_get(url, timeout=timeout_seconds)
    except GuardedHTTPError as exc:
        return {"ok": False, "error": exception_type(exc)}
    preview = _probe_body_preview(response.content)
    if response.status_code >= 300:
        return {
            "ok": False,
            "status_code": int(response.status_code),
            "error": f"HTTP Error {response.status_code}",
            "body_preview": preview,
        }
    return {
        "ok": True,
        "status_code": int(response.status_code),
        "headers": safe_http_headers(dict(response.headers.items())),
        "body_preview": preview,
    }


def _unlinked_entry(path: Path, *, directory: bool = False) -> os.stat_result | None:
    """Avoid following symlinks and Windows reparse points, including junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    if directory:
        return info if stat.S_ISDIR(info.st_mode) else None
    return info if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else None


def _log_candidates(source_dir: Path):
    for parent, directories, names in os.walk(source_dir, followlinks=False):
        root = Path(parent)
        directories[:] = [
            name
            for name in directories
            if _unlinked_entry(root / name, directory=True) is not None
        ]
        for name in names:
            path = root / name
            if path.suffix.lower() in SAFE_LOG_SUFFIXES:
                info = _unlinked_entry(path)
                if info is not None:
                    yield path, info


def _support_log_line(line: bytes) -> bytes:
    """Project complete JSON records. Never fall back to copying raw text."""
    try:
        record = json.loads(line.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        return b""
    if not isinstance(record, dict):
        return b""
    safe: dict[str, Any] = {
        key: value
        for key, value in record.items()
        if key in _LOG_METADATA
        and isinstance(value, str)
        and _LOG_LABEL.fullmatch(value)
    }
    if not safe:
        return b""
    if "message" in record:
        safe["message"] = REDACTED_CONTENT
    if "exception" in record:
        safe["exception"] = exception_type(record["exception"])
    for field in ("duration_ms", "status_code"):
        number = record.get(field)
        if (
            isinstance(number, (int, float))
            and not isinstance(number, bool)
            and 0 <= number <= 10**12
        ):
            safe[field] = number
    return (
        json.dumps(_redact_support_value(safe), sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("ascii")


def copy_recent_redacted_logs(
    *,
    source_dir: Path,
    target_dir: Path,
    max_files: int,
    max_bytes: int,
) -> None:
    if not max_files or _unlinked_entry(source_dir, directory=True) is None:
        return
    selected = heapq.nlargest(
        max_files,
        _log_candidates(source_dir),
        key=lambda item: (item[1].st_mtime_ns, item[0]),
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    for index, (path, expected) in enumerate(selected, start=1):
        name = (
            path.name
            if path.parent == source_dir and path.name in _KNOWN_LOG_NAMES
            else f"diagnostic-{index:03d}.jsonl"
        )
        try:
            source = path.open("rb")
        except FileNotFoundError:
            continue  # Rotation between inventory and open.
        with source:
            # Check identity after open, before reading any bytes.
            actual = os.fstat(source.fileno())
            if not os.path.samestat(expected, actual) or actual.st_nlink != 1:
                continue
            with (target_dir / name).open("wb") as destination:
                remaining = max_bytes
                written = 0
                while remaining:
                    line = source.readline(remaining)
                    if not line.endswith(b"\n"):
                        break
                    remaining -= len(line)
                    safe = _support_log_line(line)
                    written += len(safe)
                    if written > max_bytes:
                        break
                    destination.write(safe)


def _scrub_additional_layers(text: str) -> str:
    """Apply PrivacyRedactor (secrets/PHI/injections) and PIIRedactor (fail-closed)."""
    scrubbed = PrivacyRedactor.redact_text(text)
    redacted, _ = pii_redactor.redact_text(scrubbed)
    return redacted


def _redact_support_value(value: Any) -> Any:
    """Apply key-aware redaction before visiting any diagnostic fields."""
    return _scrub_json_tree(redact_value(value))


def _scrub_json_tree(sanitized: Any, *, _depth: int = 0) -> Any:
    """Rebuild the JSON tree with scrubbed text and only primitive scalars."""
    if _depth > 24:
        return REDACTED_CONTENT
    if isinstance(sanitized, str):
        return _scrub_additional_layers(sanitized)
    if isinstance(sanitized, dict):
        return {
            _scrub_additional_layers(str(key)): (
                REDACTED_CONTENT
                if _HEALTH_FIELD.fullmatch(str(key))
                else _scrub_json_tree(item, _depth=_depth + 1)
            )
            for key, item in sanitized.items()
        }
    if isinstance(sanitized, (list, tuple)):
        return [_scrub_json_tree(item, _depth=_depth + 1) for item in sanitized]
    if sanitized is None:
        return None
    if isinstance(sanitized, bool):
        return bool(sanitized)
    if isinstance(sanitized, int):
        return int(sanitized)
    if isinstance(sanitized, float) and math.isfinite(sanitized):
        return float(sanitized)
    return REDACTED_CONTENT


def redact_support_text(value: str) -> str:
    text = str(value)
    if text.lstrip().startswith(("{", "[")):
        try:
            payload = json.loads(text)
        except (ValueError, RecursionError):
            return REDACTED_CONTENT
        return json.dumps(_redact_support_value(payload), ensure_ascii=True)
    return _scrub_additional_layers(redact_text(text))


def safe_http_headers(headers: dict[str, str]) -> dict[str, str]:
    safe = {}
    for key, value in headers.items():
        name = key.lower()
        if name not in SAFE_HTTP_HEADERS:
            continue
        if name == "content-type":
            media_type = value.partition(";")[0].strip().lower()
            if media_type in {"application/json", "text/plain"}:
                safe[name] = media_type
        elif name == "retry-after":
            if re.fullmatch(r"[0-9]{1,6}", value):
                safe[name] = value
        elif _LOG_LABEL.fullmatch(value):
            safe[name] = redact_support_text(value)
    return safe


def write_file_inventory(bundle_root: Path) -> list[dict[str, Any]]:
    entries = [
        {
            "path": file_path.relative_to(bundle_root).as_posix(),
            "size_bytes": file_path.stat().st_size,
            "sha256": sha256_file(file_path),
            "classification": "redacted_diagnostics",
        }
        for file_path in sorted(
            path for path in bundle_root.rglob("*") if path.is_file()
        )
    ]
    # Paths here are generated by _stage, including neutral log aliases. Keep
    # these relative inventory keys intact so consumers can verify every digest.
    (bundle_root / "files.json").write_text(
        json.dumps(entries, indent=2, ensure_ascii=True), encoding="utf-8"
    )
    return entries


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def purge_support_directory(
    destination: Path,
    *,
    max_archives: int = 5,
    max_total_bytes: int = 100 * 1024 * 1024,
) -> None:
    """Bound app-owned support artifacts without touching unrelated files."""
    archive_pattern = re.compile(r"^support_bundle_\d{8}_\d{6}_\d{6}Z\.zip(?:\.enc)?$")
    archives = sorted(
        (
            path
            for path in destination.iterdir()
            if path.is_file() and archive_pattern.fullmatch(path.name)
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    retained_bytes = 0
    for index, path in enumerate(archives):
        size = path.stat().st_size
        retain = index < max_archives and retained_bytes + size <= max_total_bytes
        if retain:
            retained_bytes += size
            continue
        path.unlink(missing_ok=True)
        path.with_name(f"{path.name}.sha256").unlink(missing_ok=True)


def encrypt_archive(archive_path: Path, passphrase: str) -> Path:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = os.urandom(16)
    nonce = os.urandom(12)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000
    )
    key = kdf.derive(passphrase.encode("utf-8"))
    envelope = {
        "schema_version": "dle.support-bundle.encrypted.v1",
        "kdf": "PBKDF2-HMAC-SHA256",
        "iterations": 600_000,
        "cipher": "AES-256-GCM",
        "salt_hex": salt.hex(),
        "nonce_hex": nonce.hex(),
    }
    header = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("ascii")
    ciphertext = AESGCM(key).encrypt(nonce, archive_path.read_bytes(), header)
    encrypted_path = archive_path.with_suffix(f"{archive_path.suffix}.enc")
    encrypted_path.write_bytes(
        b"DLE-SUPPORT-BUNDLE-ENC-V1\n" + header + b"\n" + ciphertext
    )
    archive_path.unlink()
    return encrypted_path


def run_command(
    command: list[str],
    *,
    cwd: Path | None = None,
    max_chars: int = 50_000,
    timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    deadline: float | None = None,
) -> str:
    effective_timeout = timeout_seconds
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "<command skipped: aggregate timeout budget exhausted>"
        effective_timeout = min(timeout_seconds, remaining)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=effective_timeout,
        )
        output = (completed.stdout or "") + (
            ("\n" + completed.stderr) if completed.stderr else ""
        )
        output = output.strip() or "<no output>"
        return output[:max_chars] + ("\n<truncated>" if len(output) > max_chars else "")
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        return f"<command failed: {exception_type(exc)}>"


def _write_snapshot(path: Path, payload: dict[str, Any]) -> None:
    """Apply all three redactors to product-generated snapshot fields."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_redact_support_value(payload), indent=2, ensure_ascii=True),
        encoding="utf-8",
    )


def _public_status(value: object, allowed: tuple[str, ...]) -> str:
    """Return a product-owned label, never the supplied text."""
    return next((label for label in allowed if label == value), "unknown")


def _correlation_fields(data: dict[str, Any]) -> dict[str, str]:
    return {
        field: identifier
        for field in ("request_id", "correlation_id", "trace_id")
        if isinstance(identifier := data.get(field), str)
        and _LOG_LABEL.fullmatch(identifier)
    }


def _diagnostic_summary(data: dict[str, Any]) -> dict[str, Any]:
    """Allow only health indicators, bounded metrics and request correlation.

    Runtime exceptions, service payloads, credential sources and arbitrary
    extensions are not part of the support copy.
    """
    result: dict[str, Any] = _correlation_fields(data)
    if data.get("schema_version") == "dle.diagnostics.v1":
        result["schema_version"] = "dle.diagnostics.v1"
    if "status" in data:
        result["status"] = _public_status(data["status"], ("ok", "degraded"))
    config = data.get("config")
    if isinstance(config, dict):
        result["config"] = {
            "environment": _public_status(
                config.get("environment"), ("production", "development", "testing")
            )
        }
    database = data.get("database")
    if isinstance(database, dict):
        result["database"] = {
            "status": _public_status(database.get("status"), ("ok", "error"))
        }
    log_settings = data.get("logging")
    if isinstance(log_settings, dict):
        result["logging"] = {
            "format": _public_status(log_settings.get("format"), ("json", "text"))
        }
    runtime = data.get("runtime")
    if isinstance(runtime, dict):
        from backend.runtime.models import RuntimePhase

        result["runtime"] = {
            "phase": _public_status(
                runtime.get("phase"), tuple(phase.value for phase in RuntimePhase)
            ),
        }
        for flag in ("ready", "shutdown_forced"):
            if isinstance(runtime.get(flag), bool):
                result["runtime"][flag] = runtime[flag] is True
    requests = data.get("requests")
    if isinstance(requests, dict):
        measurements = {}
        for field, number in (
            ("total", requests.get("total")),
            ("inflight", requests.get("inflight")),
            ("uptime_seconds", requests.get("uptime_seconds")),
        ):
            if (
                isinstance(number, (int, float))
                and not isinstance(number, bool)
                and 0 <= number <= 10**12
            ):
                measurements[field] = number
        result["requests"] = measurements
    return result


def _redaction_markers(value: Any) -> list[str]:
    """Record detected redactions without exporting private field names or values."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [marker for item in value for marker in _redaction_markers(item)]
    if isinstance(value, str):
        if "[REDACTED_SECRET]" in value:
            return ["[REDACTED_SECRET]"]
        if REDACTED_CONTENT in value:
            return [REDACTED_CONTENT]
    return []


def write_json(path: Path, payload: Any) -> None:
    """Store only the public diagnostic projection and redaction indicators."""
    if not isinstance(payload, dict):
        raise ValueError("support_diagnostics_must_be_an_object")
    summary = _diagnostic_summary(payload)
    markers = _redaction_markers(_redact_support_value(payload))
    if markers:
        summary["redactions"] = markers
    _write_snapshot(path, summary)
