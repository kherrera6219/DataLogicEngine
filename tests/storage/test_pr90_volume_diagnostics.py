"""CFG-06 / SEC-08. Use synthetic CIM replies without probing or changing a volume."""

from functools import partial
import json
import subprocess
from unittest.mock import Mock

from flask import Flask
import pytest

from app import _register_runtime_callbacks
from backend.runtime import ApplicationRuntime, RuntimePhase
from backend.security import windows_acl
from backend.storage import data_at_rest

_VOLUME_BLOCK = "active_data_volume_encryption_not_verified"
_ACL_BLOCK = "runtime_root_acl_not_verified"


def _probe(_root):
    # Drive selection is synthetic, including when running on other platforms.
    return data_at_rest._probe_bitlocker("V:")


def _reply(conversion, protection, diagnostic=""):
    message = json.dumps(
        {"ConversionStatus": conversion, "ProtectionStatus": protection}
    )
    return subprocess.CompletedProcess([], 0, message + "\r\n", diagnostic)


@pytest.mark.parametrize(
    "locale,diagnostic",
    [
        ("en-US", "Protection off"),
        ("de-DE", "Schutz aus"),
        ("es-ES", "Protección desactivada"),
        ("ja-JP", "保護は無効です"),
    ],
)
def test_numeric_result_survives_localized_helper_diagnostics(
    tmp_path, monkeypatch, locale, diagnostic
):
    monkeypatch.setenv("LANG", locale)
    helper = Mock(return_value=_reply(1, 1, diagnostic))
    monkeypatch.setattr(subprocess, "run", helper)
    report = data_at_rest.build_at_rest_report(
        tmp_path, volume_probe=_probe, acl_probe=lambda _: True
    )
    helper.assert_called_once()
    assert helper.call_args.kwargs["env"]["LANG"] == locale
    assert report["production_ready"] and report["violations"] == []
    assert report["volume"] == {
        "status": "protected",
        "encrypted": True,
        "protection_enabled": True,
        "provider": "Win32_EncryptableVolume",
    }
    assert diagnostic not in json.dumps(report, ensure_ascii=False)


@pytest.mark.parametrize(
    "conversion,protection,encrypted,enabled",
    [
        pytest.param(0, 0, False, False, id="decrypted"),
        pytest.param(1, 0, True, False, id="suspended"),
        pytest.param(2, 1, False, True, id="encrypting"),
        pytest.param(3, 1, False, True, id="decrypting"),
        pytest.param(4, 1, False, True, id="encryption-paused"),
        pytest.param(5, 1, False, True, id="decryption-paused"),
        pytest.param(1, 2, True, False, id="protection-indeterminate"),
        pytest.param(90, 1, False, True, id="unrecognized-conversion"),
        pytest.param(1, 90, True, False, id="unrecognized-protection"),
    ],
)
def test_unverified_volume_cannot_pass_with_a_restricted_acl(
    tmp_path, monkeypatch, conversion, protection, encrypted, enabled
):
    helper = Mock(return_value=_reply(conversion, protection, "Fully Encrypted"))
    monkeypatch.setattr(subprocess, "run", helper)
    report = data_at_rest.build_at_rest_report(
        tmp_path, volume_probe=_probe, acl_probe=lambda _: True
    )
    assert report["production_ready"] is False
    assert report["violations"] == [_VOLUME_BLOCK]
    assert report["restricted_acl_verified"] is True
    assert report["volume"]["status"] != "protected"
    assert report["volume"]["encrypted"] is encrypted
    assert report["volume"]["protection_enabled"] is enabled


@pytest.mark.parametrize(
    "reply,volume_status,acl,violations",
    [
        pytest.param(
            PermissionError("private-owner"),
            "probe_failed",
            True,
            [_VOLUME_BLOCK],
            id="access-denied",
        ),
        pytest.param(
            subprocess.CalledProcessError(
                1, "fixture", stderr="private-owner: Zugriff verweigert"
            ),
            "probe_failed",
            True,
            [_VOLUME_BLOCK],
            id="cim-denied",
        ),
        pytest.param(
            subprocess.TimeoutExpired("fixture", 15, output="private-owner"),
            "probe_failed",
            False,
            [_VOLUME_BLOCK, _ACL_BLOCK],
            id="timeout-and-acl",
        ),
        pytest.param(
            subprocess.CompletedProcess([], 0, "保護は有効です private-owner", ""),
            "probe_failed",
            True,
            [_VOLUME_BLOCK],
            id="localized-text-only",
        ),
        pytest.param(_reply(1, 1), "protected", False, [_ACL_BLOCK], id="acl-only"),
    ],
)
def test_production_readiness_explains_at_rest_refusal_without_helper_output(
    tmp_path, monkeypatch, reply, volume_status, acl, violations
):
    app = Flask(__name__)
    app.config.update(DLE_PRODUCTION_MODE=True, DLE_DATA_PLANE_PROFILE="production")
    # Run only the production path check. Do not acquire ownership, start
    # managed services, update ACLs or perform a real system probe.
    registered = ApplicationRuntime(app, runtime_root=tmp_path)
    _register_runtime_callbacks(app, registered)
    runtime = ApplicationRuntime(app, runtime_root=tmp_path)
    for callback in registered._callbacks[RuntimePhase.PATHS_AND_ACL]:
        runtime.on_phase(RuntimePhase.PATHS_AND_ACL, callback)

    monkeypatch.setattr(windows_acl, "ensure_restricted_user_acl", Mock())
    monkeypatch.setattr(
        windows_acl, "verify_restricted_user_acl", Mock(return_value=acl)
    )
    monkeypatch.setattr(
        data_at_rest,
        "build_at_rest_report",
        partial(data_at_rest.build_at_rest_report, volume_probe=_probe),
    )
    helper = (
        Mock(side_effect=reply)
        if isinstance(reply, Exception)
        else Mock(return_value=reply)
    )
    monkeypatch.setattr(subprocess, "run", helper)
    with pytest.raises(RuntimeError, match="^startup_failed:paths_and_acl$"):
        runtime.start()
    helper.assert_called_once()
    assert helper.call_args.kwargs["timeout"] == 15
    report = app.extensions["dle_at_rest_report"]
    assert report["production_ready"] is False
    assert report["violations"] == violations
    assert report["volume"]["status"] == volume_status
    readiness, status = runtime.readiness()
    assert status == 503
    assert readiness["blocker_details"] == {
        "runtime:failed": "at_rest_protection_not_ready"
    }
    assert "private-owner" not in json.dumps([report, readiness])
