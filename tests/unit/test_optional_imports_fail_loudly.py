"""Optional dependencies are imported where used and fail loudly when absent.

AGENTS.md rule 2: no module attribute is set to None on import failure.
"""

import sys
from pathlib import Path

import pytest

SDK_PATH = Path(__file__).resolve().parents[2] / "sdk" / "UKG_Python_SDK"
if str(SDK_PATH) not in sys.path:
    sys.path.insert(0, str(SDK_PATH))


@pytest.mark.parametrize(
    "module_name, attributes",
    [
        ("backend.auth.windows_identity", ("win32api", "win32security")),
        ("backend.security.dpapi_store", ("win32crypt",)),
        ("backend.security.export_integrity", ()),
        ("backend.truth_engine.truth_core.agi_planner", ()),
        ("core.orchestration.location_context_engine", ("ukg_db",)),
        ("ukg_sdk.memory.redis", ("redis",)),
        ("ukg_sdk.memory.postgres", ("asyncpg",)),
        ("ukg_sdk.audit.postgres", ("asyncpg",)),
    ],
)
def test_no_module_level_none_placeholders(module_name, attributes):
    module = __import__(module_name, fromlist=["_"])
    for name in attributes:
        assert not hasattr(module, name), f"{module_name}.{name} placeholder is back"
    for name, value in vars(module).items():
        if name in {"Fernet", "AIGuardrailService", "DSQPClient", "UkgNode", "UkgEdge"}:
            assert value is not None


def test_windows_identity_without_pywin32_uses_the_dev_fallback_or_raises(monkeypatch):
    from backend.auth import windows_identity

    monkeypatch.setitem(sys.modules, "win32api", None)
    monkeypatch.setenv("ALLOW_WINDOWS_IDENTITY_FALLBACK", "true")
    assert windows_identity.get_windows_user_identity()["is_fallback"] is True

    monkeypatch.setenv("ALLOW_WINDOWS_IDENTITY_FALLBACK", "false")
    with pytest.raises(RuntimeError):
        windows_identity.get_windows_user_identity()


def test_dpapi_reports_unavailable_without_win32crypt(monkeypatch):
    from backend.security import dpapi_store

    monkeypatch.setattr(dpapi_store.importlib.util, "find_spec", lambda name: None)
    assert dpapi_store.is_available() is False
    with pytest.raises(dpapi_store.DPAPIError, match="not available"):
        dpapi_store.encrypt_data("secret")


@pytest.mark.parametrize(
    "module_name, class_name, blocked, argument",
    [
        (
            "ukg_sdk.memory.postgres",
            "PostgresMemoryAdapter",
            "asyncpg",
            "postgresql://x",
        ),
        ("ukg_sdk.audit.postgres", "PostgresAuditStore", "asyncpg", "postgresql://x"),
        ("ukg_sdk.memory.redis", "RedisMemoryAdapter", "redis.asyncio", "redis://x"),
    ],
)
def test_sdk_adapters_fail_at_construction_without_their_driver(
    monkeypatch, module_name, class_name, blocked, argument
):
    module = __import__(module_name, fromlist=["_"])
    monkeypatch.setitem(sys.modules, blocked, None)
    with pytest.raises(ImportError, match="pip install ukg-sdk"):
        getattr(module, class_name)(argument)
