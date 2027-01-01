"""Unit tests for the SHA-256 prompt version registry and async bridge."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prompts import (
    DEFAULT_MANIFEST_PATH,
    PINS_FILE_ENV,
    PROMPT_MANIFEST_ENV,
    PromptIntegrityError,
    PromptNotFoundError,
    PromptVersionRecord,
    PromptVersionRegistry,
    get_prompt_registry,
    run_coro_sync_with_timeout,
)
from backend.prompts.registry import compute_prompt_sha256


def _write_manifest(
    tmp_path: Path,
    *,
    versions: dict[str, dict[str, str]] | None = None,
    active_version: str = "1.0.0",
    pinned_versions: dict[str, str] | None = None,
    schema_version: str = "dle.prompt-manifest.v1",
) -> Path:
    v1_text = "System prompt version one."
    v2_text = "System prompt version two."
    manifest = {
        "schema_version": schema_version,
        "pinned_versions": pinned_versions or {},
        "prompts": {
            "sample_prompt": {
                "active_version": active_version,
                "versions": versions
                if versions is not None
                else {
                    "1.0.0": {
                        "content": v1_text,
                        "sha256": compute_prompt_sha256(v1_text),
                        "description": "v1",
                    },
                    "2.0.0": {
                        "content": v2_text,
                        "sha256": compute_prompt_sha256(v2_text),
                        "description": "v2",
                    },
                },
            }
        },
    }
    path = tmp_path / "prompt_manifest.v1.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_default_manifest_loads_and_verifies_all_digests():
    registry = PromptVersionRegistry(DEFAULT_MANIFEST_PATH)
    prompt_ids = registry.list_prompt_ids()
    assert prompt_ids == (
        "dsqp_persona_construction",
        "governed_request_system",
        "governed_response_depth_instruction",
        "governed_web_search_addendum",
    )
    for prompt_id in prompt_ids:
        record = registry.get_active(prompt_id)
        assert record.sha256 == compute_prompt_sha256(record.content)
        meta = registry.trace_metadata(prompt_id)
        assert meta == {
            "prompt_id": prompt_id,
            "prompt_version": record.prompt_version,
            "sha256": record.sha256,
        }


def test_pinned_rollback_precedence_and_immutability(tmp_path, monkeypatch):
    manifest_path = _write_manifest(
        tmp_path,
        active_version="2.0.0",
        pinned_versions={"sample_prompt": "1.0.0"},
    )
    # Manifest pin rolls back active_version 2.0.0 -> 1.0.0.
    reg = PromptVersionRegistry(manifest_path)
    assert reg.active_version("sample_prompt") == "1.0.0"
    assert reg.get_active("sample_prompt").content == "System prompt version one."

    # Pins file overrides manifest pin.
    pins_file = tmp_path / "pins.json"
    pins_file.write_text(json.dumps({"sample_prompt": "2.0.0"}), encoding="utf-8")
    monkeypatch.setenv(PINS_FILE_ENV, str(pins_file))
    reg_file = PromptVersionRegistry(manifest_path)
    assert reg_file.active_version("sample_prompt") == "2.0.0"

    # Environment variable pin overrides pins file.
    monkeypatch.setenv("DLE_PROMPT_PIN_SAMPLE_PROMPT", "1.0.0")
    reg_env = PromptVersionRegistry(manifest_path)
    assert reg_env.active_version("sample_prompt") == "1.0.0"

    # Explicit override wins over env var.
    reg_override = PromptVersionRegistry(
        manifest_path, pins_override={"sample_prompt": "2.0.0"}
    )
    assert reg_override.active_version("sample_prompt") == "2.0.0"

    # Records and mapping views are immutable.
    record = reg_override.get_active("sample_prompt")
    with pytest.raises(AttributeError):
        record.content = "mutated"  # type: ignore[misc]
    with pytest.raises(TypeError):
        reg_override.pinned_versions["sample_prompt"] = "1.0.0"  # type: ignore[index]


def test_tamper_and_schema_errors_fail_closed(tmp_path):
    tampered_path = _write_manifest(
        tmp_path,
        versions={
            "1.0.0": {
                "content": "Tampered text.",
                "sha256": compute_prompt_sha256("Original text."),
            }
        },
    )
    with pytest.raises(PromptIntegrityError, match="SHA-256 mismatch"):
        PromptVersionRegistry(tampered_path)

    bad_digest_path = _write_manifest(
        tmp_path,
        versions={
            "1.0.0": {
                "content": "Some prompt.",
                "sha256": "not-a-hex-digest",
            }
        },
    )
    with pytest.raises(PromptIntegrityError, match="malformed sha256"):
        PromptVersionRegistry(bad_digest_path)

    bad_schema_path = _write_manifest(
        tmp_path, schema_version="dle.prompt-manifest.v99"
    )
    with pytest.raises(PromptIntegrityError, match="schema_version"):
        PromptVersionRegistry(bad_schema_path)

    empty_content_path = _write_manifest(
        tmp_path,
        versions={
            "1.0.0": {
                "content": "",
                "sha256": compute_prompt_sha256(""),
            }
        },
    )
    with pytest.raises(PromptIntegrityError, match="non-empty text"):
        PromptVersionRegistry(empty_content_path)

    bad_json_path = tmp_path / "broken.json"
    bad_json_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(PromptIntegrityError, match="Invalid JSON"):
        PromptVersionRegistry(bad_json_path)


def test_missing_prompt_or_pinned_version_raises_not_found(tmp_path):
    valid_path = _write_manifest(tmp_path)
    reg = PromptVersionRegistry(valid_path)
    with pytest.raises(PromptNotFoundError, match="Unknown prompt_id"):
        reg.get("does_not_exist")
    with pytest.raises(PromptNotFoundError, match="not found"):
        reg.get("sample_prompt", "9.9.9")

    bad_pin_path = _write_manifest(tmp_path, pinned_versions={"sample_prompt": "9.9.9"})
    with pytest.raises(PromptNotFoundError, match="does not exist"):
        PromptVersionRegistry(bad_pin_path)


def test_record_verify_detects_post_construction_tampering():
    text = "Immutable instruction."
    record = PromptVersionRecord(
        prompt_id="p1",
        prompt_version="1.0.0",
        content=text,
        sha256=compute_prompt_sha256(text),
    )
    record.verify()
    fake = SimpleNamespace(
        prompt_id="p1",
        prompt_version="1.0.0",
        content="Altered instruction.",
        sha256=record.sha256,
    )
    with pytest.raises(PromptIntegrityError, match="SHA-256 mismatch"):
        PromptVersionRecord.verify(fake)  # type: ignore[arg-type]


def test_singleton_reload_honors_manifest_env(tmp_path, monkeypatch):
    manifest_path = _write_manifest(tmp_path, active_version="1.0.0")
    monkeypatch.setenv(PROMPT_MANIFEST_ENV, str(manifest_path))
    try:
        reloaded = get_prompt_registry(reload=True)
        assert reloaded.list_prompt_ids() == ("sample_prompt",)
    finally:
        monkeypatch.delenv(PROMPT_MANIFEST_ENV, raising=False)
        get_prompt_registry(reload=True)


def test_async_bridge_returns_value_and_propagates_error_without_loop():
    async def _ok() -> str:
        await asyncio.sleep(0)
        return "bridge-ok"

    async def _boom() -> None:
        raise RuntimeError("bridge-boom")

    assert run_coro_sync_with_timeout(_ok(), timeout_seconds=2.0) == "bridge-ok"
    with pytest.raises(RuntimeError, match="bridge-boom"):
        run_coro_sync_with_timeout(_boom(), timeout_seconds=2.0)


def test_async_bridge_preserves_timeout_raised_by_coroutine():
    original = TimeoutError("operation deadline")

    async def _fail() -> None:
        raise original

    with pytest.raises(TimeoutError) as captured:
        run_coro_sync_with_timeout(_fail(), timeout_seconds=2.0)
    assert captured.value is original


def test_async_bridge_cancels_task_and_child_on_timeout_without_loop():
    events: list[str] = []

    async def _slow_with_child() -> str:
        async def _child() -> None:
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                events.append("child_cancelled")
                raise

        child = asyncio.create_task(_child())
        try:
            await asyncio.sleep(10)
            return "never"
        except asyncio.CancelledError:
            events.append("parent_cancelled")
            raise
        finally:
            child.cancel()

    with pytest.raises(TimeoutError, match=r"exceeded timeout of 0\.050s"):
        run_coro_sync_with_timeout(_slow_with_child(), timeout_seconds=0.05)

    assert "parent_cancelled" in events
    assert "child_cancelled" in events


@pytest.mark.asyncio
async def test_async_bridge_inside_running_loop_returns_and_cancels_on_timeout():
    async def _quick() -> int:
        await asyncio.sleep(0.01)
        return 42

    assert run_coro_sync_with_timeout(_quick(), timeout_seconds=2.0) == 42

    # Thread-safe flag since bridge runs on a dedicated worker thread.
    flags = {"cancelled": False}

    async def _hung() -> None:
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            flags["cancelled"] = True
            raise

    with pytest.raises(TimeoutError, match="exceeded timeout"):
        run_coro_sync_with_timeout(_hung(), timeout_seconds=0.05)

    assert flags["cancelled"] is True


@pytest.mark.parametrize("bad_timeout", [0, -1.0, float("nan"), float("inf"), True])
def test_async_bridge_rejects_invalid_timeout(bad_timeout):
    async def _noop() -> None:
        return None

    coro = _noop()
    with pytest.raises(ValueError, match="finite positive"):
        run_coro_sync_with_timeout(coro, timeout_seconds=bad_timeout)
