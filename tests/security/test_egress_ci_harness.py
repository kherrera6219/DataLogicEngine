"""CI egress harness proving zero non-allowlisted outbound sockets (CR-B5).

Covers local startup/profile evaluation, governance/blockchain-anchor stubs,
observability/support-bundle/logging paths, local OCR preparation, retired SSO,
and deterministic fuzzing against ``EgressPolicy`` / ``GuardedHTTPTransport``.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import random
import socket
import subprocess
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import cv2
import httpx
import numpy as np
import pytest
from flask import Flask

from backend.auth import sso
from backend.config.settings import Settings
from backend.observability.support_bundle import redact_support_text
from backend.runtime.production_profile import (
    assess_production_profile,
    build_egress_config_digest,
)
from backend.services import image_ocr
from backend.truth_engine.truth_link.blockchain_adapter import MerkleTree
from core.security.egress_guard import (
    EgressDenied,
    EgressPolicy,
    GuardedHTTPTransport,
)

_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _is_loopback_target(host: object) -> bool:
    if not isinstance(host, str):
        return False
    normalized = host.strip().lower().strip("[]")
    if normalized in _ALLOWED_LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


@contextmanager
def _block_non_loopback_sockets():
    """Intercept outbound socket connection attempts and deny non-loopback targets."""
    attempts: list[dict[str, Any]] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_create_connection = socket.create_connection

    def _record_and_check(address: Any, api: str) -> None:
        host = address[0] if isinstance(address, tuple) and address else str(address)
        if not _is_loopback_target(host):
            attempts.append({"api": api, "host": host})
            raise AssertionError(
                f"Blocked non-allowlisted outbound socket via {api} to {host!r}"
            )

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        _record_and_check(address, "socket.connect")
        return real_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> Any:
        _record_and_check(address, "socket.connect_ex")
        return real_connect_ex(self, address)

    def guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        _record_and_check(address, "socket.create_connection")
        return real_create_connection(address, *args, **kwargs)

    with (
        patch.object(socket.socket, "connect", guarded_connect),
        patch.object(socket.socket, "connect_ex", guarded_connect_ex),
        patch.object(socket, "create_connection", guarded_create_connection),
    ):
        yield attempts


def _make_valid_png_bytes() -> bytes:
    image = np.full((16, 32, 3), 255, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def test_cr_b5_local_startup_governance_observability_ocr_make_zero_outbound_sockets(
    monkeypatch, tmp_path
):
    """Exercise local startup, governance, observability, SSO, and OCR paths."""
    env = {
        "FLASK_ENV": "production",
        "PYTHON_DOTENV_DISABLED": "1",
        "IS_DESKTOP_APP": "true",
        "DLE_DESKTOP_SECRET_HANDOFF": "true",
        "SESSION_SECRET": "synthetic-ci-egress-session",
        "ENCRYPTION_KEK_SECRET": "k" * 32,
        "CORS_ORIGINS": "app://dashboard,app://-",
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": "false",
        "DLE_DATA_PLANE_PROFILE": "qualification",
    }

    with _block_non_loopback_sockets() as attempts:
        # 1. Startup / config / CR-B6 egress digest paths
        profile = assess_production_profile(env)
        assert profile["accepted"] is True
        assert profile["release_authorized"] is False
        digest = build_egress_config_digest(env)
        assert len(digest["egress_config_sha256"]) == 64
        assert "synthetic" not in json.dumps(digest)
        validation = Settings.validate(
            {
                "API_GATEWAY_PORT": "5000",
                "FRONTEND_PORT": "3000",
                "LOG_LEVEL": "INFO",
            }
        )
        assert validation["valid"] is True

        # 2. Governance / local-only Merkle hashing (external Web3 disabled)
        tree = MerkleTree(["claim-alpha", "claim-beta"])
        assert len(tree.root) == 64

        # 3. Observability redaction + remote syslog denial
        fake_key = "sk-" + "proj-" + "secretvalue1234567890"
        scrubbed = redact_support_text(f"api_key={fake_key}")
        assert fake_key not in scrubbed

        from backend.logging_config import _configure_root_handlers

        monkeypatch.setenv("LOG_AGGREGATION_HOST", "collector.outside.example")
        root = logging.getLogger()
        previous_handlers = list(root.handlers)
        with patch("backend.logging_config.logging.handlers.SysLogHandler") as syslog:
            with pytest.raises(EgressDenied):
                _configure_root_handlers(
                    log_level=logging.INFO,
                    log_format="json",
                    log_file=str(tmp_path / "egress-harness.log"),
                )
            syslog.assert_not_called()
        assert root.handlers == previous_handlers

        # 4. Retired SSO fails closed before any network I/O
        flask_app = Flask(__name__)
        flask_app.config["OIDC_CLIENT_ID"] = "synthetic-client-id"
        with flask_app.app_context():
            with pytest.raises(EgressDenied):
                sso.login_sso()
            with pytest.raises(EgressDenied):
                sso.handle_sso_callback()

        # 5. Local OCR header check, pixel re-encode, and mocked stdin/stdout invocation
        png_bytes = _make_valid_png_bytes()
        width, height, mode = image_ocr._image_header(png_bytes, "PNG")
        assert (width, height) == (32, 16)
        assert mode == "RGB"
        prepared = image_ocr._prepare_scan(png_bytes, "PNG", width, height)
        assert prepared.startswith(b"\x89PNG")

        fake_ps = (
            tmp_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        )
        fake_ps.parent.mkdir(parents=True)
        fake_ps.write_bytes(b"stub")
        linux_exe = tmp_path / "tesseract"
        linux_exe.write_bytes(b"stub")
        # Scope platform and executable discovery to the OCR module. Exercise
        # both command builders on every runner without starting any process.
        host = SimpleNamespace(
            environ={"SystemRoot": str(tmp_path)},
            get_exec_path=lambda: [str(tmp_path)],
        )
        finder = SimpleNamespace(
            which=lambda path: path if Path(path).is_file() else None
        )
        for platform in ("win32", "linux"):
            with (
                patch.object(image_ocr, "sys", SimpleNamespace(platform=platform)),
                patch.object(image_ocr, "os", host),
                patch.object(image_ocr, "shutil", finder),
                patch.object(
                    image_ocr.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(
                        args=[], returncode=0, stdout=b"ok", stderr=b""
                    ),
                ) as run_mock,
            ):
                ocr_result = image_ocr.extract_image_text(png_bytes, "PNG")
                assert ocr_result["text"] == "ok"
                run_mock.assert_called_once()
                cmd = run_mock.call_args.args[0]
                options = run_mock.call_args.kwargs
                assert options["stdout"] == subprocess.PIPE
                assert options["shell"] is False
                if platform == "win32":
                    assert cmd[0] == str(fake_ps)
                    assert "-EncodedCommand" in cmd
                    assert base64.b64decode(options["input"], validate=True) == prepared
                else:
                    assert cmd == [str(linux_exe), "stdin", "stdout", "-l", "eng"]
                    assert options["input"] == prepared
                assert not any("http://" in part or "https://" in part for part in cmd)

    assert attempts == []

    attestation_path = os.environ.get("DLE_EGRESS_ATTESTATION_PATH")
    if attestation_path:
        target = Path(attestation_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "schema_version": "dle.cr-b5-egress-attestation.v1",
                    "revision": os.environ.get("GITHUB_SHA"),
                    "generated_at": datetime.now(UTC).isoformat(),
                    "status": "pass",
                    "platform": os.name,
                    "scope": "Non-loopback Python socket connection attempts on the listed synthetic paths",
                    "excluded_surfaces": [
                        "loopback and DNS activity",
                        "native and child-process network activity",
                        "installed desktop and operating system traffic",
                        "model calls",
                    ],
                    "blocked_outbound_attempts": len(attempts),
                    "paths_verified": [
                        "startup_production_profile",
                        "cr_b6_egress_digest",
                        "settings_validate",
                        "governance_merkle_local_only",
                        "observability_redaction",
                        "syslog_egress_denial",
                        "sso_retired_fail_closed",
                        "ocr_local_stdin_stdout",
                        "ocr_subprocess_mocked_windows_and_linux",
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def test_cr_b5_unconfigured_provider_hosts_are_blocked_before_transport(monkeypatch):
    """OpenAI, Google, and Anthropic endpoints are denied when not allowlisted."""

    def fail_if_called(_transport: Any, _request: Any) -> Any:
        pytest.fail("Unallowlisted provider destination reached HTTP transport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail_if_called)
    policy = EgressPolicy()
    targets = (
        "https://api.openai.com/v1/responses",
        "https://generativelanguage.googleapis.com/v1beta/models",
        "https://api.anthropic.com/v1/messages",
        "https://telemetry.invalid/v1/events",
    )
    with _block_non_loopback_sockets() as attempts:
        with httpx.Client(
            transport=GuardedHTTPTransport(policy), trust_env=False
        ) as client:
            for url in targets:
                with pytest.raises(EgressDenied):
                    client.get(url)
    assert attempts == []


def test_cr_b5_deterministic_fuzzing_cannot_bypass_egress_policy(monkeypatch):
    """Deterministic seed fuzzing verifies zero bypasses and zero outbound sockets."""

    def fail_if_called(_transport: Any, _request: Any) -> Any:
        pytest.fail("Fuzzed request reached HTTP transport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail_if_called)

    rng = random.Random(20261231)
    policy = EgressPolicy.for_endpoint("https://allowed-model.example:443/v1")
    schemes = ("http", "https", "ftp", "file", "ws", "wss")
    host_candidates = (
        "allowed-model.example.evil.com",
        "evil.com",
        "allowed-model.example@evil.com",
        "127.0.0.1.nip.io",
        "169.254.169.254",
        "[::1]",
        "api.openai.com",
        "api.anthropic.com",
        "generativelanguage.googleapis.com",
        "allowed-model.example:444",
    )

    with _block_non_loopback_sockets() as attempts:
        with httpx.Client(
            transport=GuardedHTTPTransport(policy), trust_env=False
        ) as client:
            for _ in range(40):
                scheme = rng.choice(schemes)
                host = rng.choice(host_candidates)
                path = "/" + "".join(
                    rng.choices("abcdefghijklmnopqrstuvwxyz0123456789/_-", k=12)
                )
                url = f"{scheme}://{host}{path}"
                with pytest.raises((EgressDenied, httpx.UnsupportedProtocol)):
                    client.get(url, headers={"Host": rng.choice(host_candidates)})

            # Host-header spoofing against the allowlisted origin must also fail.
            for spoof in ("evil.example", "allowed-model.example.attacker.test"):
                with pytest.raises(EgressDenied):
                    client.get(
                        "https://allowed-model.example/v1/models",
                        headers={"Host": spoof},
                    )

            # Invalid policy endpoints must fail closed.
            bad_endpoints = (
                "",
                "ftp://allowed-model.example/v1",
                "https://*.example/v1",
                "https://user:pass@allowed-model.example/v1",
                "https://allowed-model.example/v1?api_key=leak",
                "https://allowed-model.example/v1#frag",
            )
            for bad in bad_endpoints:
                with pytest.raises(EgressDenied):
                    EgressPolicy.for_endpoint(bad)

    assert attempts == []
