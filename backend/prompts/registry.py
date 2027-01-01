"""Immutable SHA-256-verified prompt version registry with local rollback pins."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

SCHEMA_VERSION = "dle.prompt-manifest.v1"
PROMPT_MANIFEST_ENV = "DLE_PROMPT_MANIFEST_PATH"
PINS_FILE_ENV = "DLE_PROMPT_PINS_FILE"
_PIN_ENV_PREFIX = "DLE_PROMPT_PIN_"
DEFAULT_MANIFEST_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "prompt_manifest.v1.json"
)
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_HANDLE_RE = re.compile(r"^([A-Za-z0-9._-]+)@sha256:([0-9a-f]{64})$")


class PromptApprovalState(StrEnum):
    """Explicit lifecycle state for a prompt version."""

    DRAFT = "draft"
    APPROVED = "approved"
    SUPERSEDED = "superseded"
    ROLLED_BACK = "rolled_back"


VALID_APPROVAL_STATES: frozenset[str] = frozenset(s.value for s in PromptApprovalState)


class PromptRegistryError(RuntimeError):
    """Base error for prompt manifest loading, lookup, or integrity failures."""


class PromptIntegrityError(PromptRegistryError):
    """Raised when a prompt version fails SHA-256 verification or schema checks."""


class PromptNotFoundError(PromptRegistryError):
    """Raised when a requested prompt ID or pinned version does not exist."""


def compute_prompt_sha256(content: str) -> str:
    """Return the canonical lowercase UTF-8 SHA-256 hex digest for prompt text."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def format_prompt_handle(prompt_id: str, sha256_hex: str) -> str:
    """Format an immutable content-addressed handle: ``prompt_id@sha256:<hex64>``."""
    if not prompt_id or not re.fullmatch(r"[A-Za-z0-9._-]+", prompt_id):
        raise PromptIntegrityError(f"Invalid prompt_id for handle: {prompt_id!r}")
    if not isinstance(sha256_hex, str) or not _SHA256_HEX_RE.fullmatch(sha256_hex):
        raise PromptIntegrityError(
            f"Malformed sha256 digest for handle: {sha256_hex!r}"
        )
    return f"{prompt_id}@sha256:{sha256_hex}"


def parse_prompt_handle(handle: str) -> tuple[str, str]:
    """Parse and validate a ``prompt_id@sha256:<hex64>`` handle."""
    if not isinstance(handle, str):
        raise PromptIntegrityError(
            f"Prompt handle must be a string, got {type(handle).__name__}"
        )
    match = _HANDLE_RE.fullmatch(handle.strip())
    if match is None:
        raise PromptIntegrityError(
            f"Malformed content-addressed prompt handle: {handle!r} "
            "(expected prompt_id@sha256:<64 lowercase hex chars>)"
        )
    return match.group(1), match.group(2)


def _compute_unified_diff(
    old_content: str,
    new_content: str,
    *,
    from_label: str,
    to_label: str,
) -> tuple[str, str]:
    diff_text = "".join(
        difflib.unified_diff(
            old_content.splitlines(keepends=True),
            new_content.splitlines(keepends=True),
            fromfile=from_label,
            tofile=to_label,
        )
    )
    diff_sha256 = compute_prompt_sha256(diff_text)
    return diff_text, diff_sha256


@dataclass(frozen=True, slots=True)
class PromptAuditEntry:
    """One append-only audit entry capturing prompt state transitions and diffs."""

    seq: int
    timestamp: str
    action: str
    prompt_id: str
    from_handle: str | None
    to_handle: str
    from_state: str | None
    to_state: str
    actor: str
    reason: str
    diff_sha256: str
    unified_diff: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "action": self.action,
            "prompt_id": self.prompt_id,
            "from_handle": self.from_handle,
            "to_handle": self.to_handle,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "actor": self.actor,
            "reason": self.reason,
            "diff_sha256": self.diff_sha256,
            "unified_diff": self.unified_diff,
        }


@dataclass(frozen=True, slots=True)
class PromptVersionRecord:
    """One immutable, SHA-256-fingerprinted prompt version."""

    prompt_id: str
    prompt_version: str
    content: str
    sha256: str
    description: str = ""
    created_at: str = ""
    approval_state: str = PromptApprovalState.APPROVED.value

    def __post_init__(self) -> None:
        self.verify()

    @property
    def handle(self) -> str:
        return format_prompt_handle(self.prompt_id, self.sha256)

    def verify(self) -> None:
        """Fail closed if the stored digest is malformed or does not match content."""
        if not self.prompt_id or not self.prompt_version:
            raise PromptIntegrityError("prompt_id and prompt_version must be non-empty")
        if not isinstance(self.content, str) or not self.content:
            raise PromptIntegrityError(
                f"Prompt {self.prompt_id}@{self.prompt_version} content must be non-empty text"
            )
        if not isinstance(self.sha256, str) or not _SHA256_HEX_RE.fullmatch(
            self.sha256
        ):
            raise PromptIntegrityError(
                f"Prompt {self.prompt_id}@{self.prompt_version} has malformed sha256 digest"
            )
        state = getattr(self, "approval_state", PromptApprovalState.APPROVED.value)
        if state not in VALID_APPROVAL_STATES:
            raise PromptIntegrityError(
                f"Prompt {self.prompt_id}@{self.prompt_version} has invalid approval_state: {state!r}"
            )
        actual = compute_prompt_sha256(self.content)
        if actual != self.sha256:
            raise PromptIntegrityError(
                f"SHA-256 mismatch for prompt {self.prompt_id}@{self.prompt_version}: "
                f"expected {self.sha256}, got {actual}"
            )

    def trace_metadata(self) -> dict[str, str]:
        """Return the compact provenance record persisted on run traces."""
        return {
            "prompt_id": self.prompt_id,
            "prompt_version": self.prompt_version,
            "sha256": self.sha256,
        }


class PromptVersionRegistry:
    """Load and serve immutable prompt versions with config-pinned rollback."""

    def __init__(
        self,
        manifest_path: str | Path | None = None,
        *,
        pins_override: Mapping[str, str] | None = None,
        pins_file: str | Path | None = None,
    ) -> None:
        resolved_path = Path(
            manifest_path
            if manifest_path is not None
            else (os.environ.get(PROMPT_MANIFEST_ENV) or DEFAULT_MANIFEST_PATH)
        )
        self.manifest_path = resolved_path
        raw = self._load_json_object(resolved_path, label="prompt manifest")
        if raw.get("schema_version") != SCHEMA_VERSION:
            raise PromptIntegrityError(
                f"Unsupported prompt manifest schema_version: {raw.get('schema_version')!r}"
            )

        raw_prompts = raw.get("prompts")
        if not isinstance(raw_prompts, dict) or not raw_prompts:
            raise PromptIntegrityError(
                "Prompt manifest 'prompts' must be a non-empty object"
            )

        manifest_pins_raw = raw.get("pinned_versions") or {}
        if not isinstance(manifest_pins_raw, dict):
            raise PromptIntegrityError(
                "Prompt manifest 'pinned_versions' must be an object"
            )

        records: dict[str, Mapping[str, PromptVersionRecord]] = {}
        active_defaults: dict[str, str] = {}
        for prompt_id, spec in raw_prompts.items():
            if not isinstance(prompt_id, str) or not isinstance(spec, dict):
                raise PromptIntegrityError(f"Invalid prompt entry: {prompt_id!r}")
            raw_versions = spec.get("versions")
            if not isinstance(raw_versions, dict) or not raw_versions:
                raise PromptIntegrityError(
                    f"Prompt {prompt_id!r} must declare at least one version"
                )
            version_map: dict[str, PromptVersionRecord] = {}
            for version, entry in raw_versions.items():
                if not isinstance(version, str) or not isinstance(entry, dict):
                    raise PromptIntegrityError(
                        f"Invalid version entry for {prompt_id}@{version!r}"
                    )
                raw_state = entry.get(
                    "approval_state", PromptApprovalState.APPROVED.value
                )
                if (
                    not isinstance(raw_state, str)
                    or raw_state not in VALID_APPROVAL_STATES
                ):
                    raise PromptIntegrityError(
                        f"Prompt {prompt_id}@{version} has invalid approval_state: {raw_state!r}"
                    )
                record = PromptVersionRecord(
                    prompt_id=prompt_id,
                    prompt_version=version,
                    content=entry.get("content", ""),
                    sha256=entry.get("sha256", ""),
                    description=str(entry.get("description") or ""),
                    created_at=str(entry.get("created_at") or ""),
                    approval_state=raw_state,
                )
                version_map[version] = record
            records[prompt_id] = version_map
            default_version = spec.get("active_version")
            if not isinstance(default_version, str) or not default_version:
                raise PromptIntegrityError(
                    f"Prompt {prompt_id!r} must declare a non-empty active_version"
                )
            if default_version not in version_map:
                raise PromptNotFoundError(
                    f"Prompt {prompt_id!r} active_version {default_version!r} is missing"
                )
            active_defaults[prompt_id] = default_version

        self._lock = threading.RLock()
        self._records_by_id: dict[str, dict[str, PromptVersionRecord]] = {
            pid: dict(vmap) for pid, vmap in records.items()
        }
        self._records_by_handle: dict[str, PromptVersionRecord] = {}
        self._prior_approved_handles: dict[str, set[str]] = {}
        self._audit_log: list[PromptAuditEntry] = []
        for pid, vmap in self._records_by_id.items():
            approved_handles = self._prior_approved_handles.setdefault(pid, set())
            for rec in vmap.values():
                self._records_by_handle[rec.handle] = rec
                if rec.approval_state in {
                    PromptApprovalState.APPROVED.value,
                    PromptApprovalState.SUPERSEDED.value,
                    PromptApprovalState.ROLLED_BACK.value,
                }:
                    approved_handles.add(rec.handle)
        self._schema_version = SCHEMA_VERSION

        resolved_pins: dict[str, str] = dict(active_defaults)
        for prompt_id, version in manifest_pins_raw.items():
            if not isinstance(version, str) or not version.strip():
                raise PromptIntegrityError(
                    f"Manifest pin for {prompt_id!r} must be a non-empty string"
                )
            resolved_pins[prompt_id] = version.strip()

        effective_pins_file = (
            pins_file if pins_file is not None else os.environ.get(PINS_FILE_ENV)
        )
        if effective_pins_file:
            file_pins = self._load_json_object(
                Path(effective_pins_file), label="prompt pins file"
            )
            for prompt_id, version in file_pins.items():
                if not isinstance(version, str) or not version.strip():
                    raise PromptIntegrityError(
                        f"Pins file entry for {prompt_id!r} must be a non-empty string"
                    )
                resolved_pins[prompt_id] = version.strip()

        for prompt_id in records:
            env_name = _PIN_ENV_PREFIX + re.sub(r"[^A-Za-z0-9]", "_", prompt_id).upper()
            env_pin = os.environ.get(env_name)
            if env_pin is not None and env_pin.strip():
                resolved_pins[prompt_id] = env_pin.strip()

        if pins_override:
            for prompt_id, version in pins_override.items():
                if not isinstance(version, str) or not version.strip():
                    raise PromptIntegrityError(
                        f"Override pin for {prompt_id!r} must be a non-empty string"
                    )
                resolved_pins[prompt_id] = version.strip()

        for prompt_id, version in resolved_pins.items():
            if prompt_id not in self._records_by_id:
                raise PromptNotFoundError(
                    f"Pinned prompt_id {prompt_id!r} is not in the manifest"
                )
            if version not in self._records_by_id[prompt_id]:
                raise PromptNotFoundError(
                    f"Pinned version {version!r} does not exist for prompt {prompt_id!r}"
                )

        self._pins: dict[str, str] = dict(resolved_pins)

    @property
    def schema_version(self) -> str:
        return self._schema_version

    @property
    def pinned_versions(self) -> Mapping[str, str]:
        with self._lock:
            return MappingProxyType(dict(self._pins))

    def list_prompt_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._records_by_id))

    def list_versions(self, prompt_id: str) -> tuple[str, ...]:
        with self._lock:
            versions = self._records_by_id.get(prompt_id)
            if versions is None:
                raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
            return tuple(sorted(versions))

    def active_version(self, prompt_id: str) -> str:
        with self._lock:
            version = self._pins.get(prompt_id)
            if version is None:
                raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
            return version

    def get(self, prompt_id: str, version: str | None = None) -> PromptVersionRecord:
        with self._lock:
            versions = self._records_by_id.get(prompt_id)
            if versions is None:
                raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
            selected = version if version is not None else self._pins[prompt_id]
            record = versions.get(selected)
            if record is None:
                raise PromptNotFoundError(
                    f"Version {selected!r} not found for prompt {prompt_id!r}"
                )
            record.verify()
            return record

    def get_by_handle(
        self, handle: str, *, require_approved: bool = False
    ) -> PromptVersionRecord:
        """Resolve an immutable ``prompt_id@sha256:<hex64>`` handle and verify integrity."""
        prompt_id, expected_sha = parse_prompt_handle(handle)
        with self._lock:
            record = self._records_by_handle.get(f"{prompt_id}@sha256:{expected_sha}")
            if record is None:
                raise PromptNotFoundError(
                    f"Content-addressed prompt handle not found: {handle!r}"
                )
            record.verify()
            if record.prompt_id != prompt_id or record.sha256 != expected_sha:
                raise PromptIntegrityError(
                    f"Handle mismatch for {handle!r}: resolved {record.handle!r}"
                )
            if (
                require_approved
                and record.approval_state != PromptApprovalState.APPROVED.value
            ):
                raise PromptIntegrityError(
                    f"Prompt handle {handle!r} is in state {record.approval_state!r}, not 'approved'"
                )
            return record

    def _resolve_target_locked(
        self, prompt_id: str, version_or_handle: str
    ) -> PromptVersionRecord:
        versions = self._records_by_id.get(prompt_id)
        if versions is None:
            raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
        if "@sha256:" in version_or_handle:
            parsed_id, expected_sha = parse_prompt_handle(version_or_handle)
            if parsed_id != prompt_id:
                raise PromptIntegrityError(
                    f"Handle {version_or_handle!r} does not belong to prompt_id {prompt_id!r}"
                )
            record = self._records_by_handle.get(f"{parsed_id}@sha256:{expected_sha}")
            if record is None:
                raise PromptNotFoundError(
                    f"Prompt handle not found: {version_or_handle!r}"
                )
            record.verify()
            return record
        record = versions.get(version_or_handle)
        if record is None:
            raise PromptNotFoundError(
                f"Version {version_or_handle!r} not found for prompt {prompt_id!r}"
            )
        record.verify()
        return record

    def _replace_record_state_locked(
        self, record: PromptVersionRecord, new_state: PromptApprovalState
    ) -> PromptVersionRecord:
        updated = PromptVersionRecord(
            prompt_id=record.prompt_id,
            prompt_version=record.prompt_version,
            content=record.content,
            sha256=record.sha256,
            description=record.description,
            created_at=record.created_at,
            approval_state=new_state.value,
        )
        self._records_by_id[updated.prompt_id][updated.prompt_version] = updated
        self._records_by_handle[updated.handle] = updated
        return updated

    def _append_audit_locked(
        self,
        *,
        action: str,
        prompt_id: str,
        from_record: PromptVersionRecord | None,
        to_record: PromptVersionRecord,
        from_state: str | None,
        actor: str,
        reason: str,
    ) -> PromptAuditEntry:
        diff_text, diff_sha = _compute_unified_diff(
            from_record.content if from_record is not None else "",
            to_record.content,
            from_label=from_record.handle if from_record is not None else "/dev/null",
            to_label=to_record.handle,
        )
        entry = PromptAuditEntry(
            seq=len(self._audit_log) + 1,
            timestamp=datetime.now(UTC).isoformat(),
            action=action,
            prompt_id=prompt_id,
            from_handle=from_record.handle if from_record is not None else None,
            to_handle=to_record.handle,
            from_state=from_state,
            to_state=to_record.approval_state,
            actor=actor,
            reason=reason,
            diff_sha256=diff_sha,
            unified_diff=diff_text,
        )
        self._audit_log.append(entry)
        return entry

    def register_version(
        self,
        prompt_id: str,
        prompt_version: str,
        content: str,
        *,
        actor: str = "system",
        reason: str = "",
        description: str = "",
        created_at: str = "",
    ) -> PromptVersionRecord:
        """Register a new immutable prompt version in ``draft`` state."""
        digest = compute_prompt_sha256(content)
        record = PromptVersionRecord(
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            content=content,
            sha256=digest,
            description=description,
            created_at=created_at or datetime.now(UTC).isoformat(),
            approval_state=PromptApprovalState.DRAFT.value,
        )
        with self._lock:
            versions = self._records_by_id.setdefault(prompt_id, {})
            if prompt_version in versions:
                raise PromptIntegrityError(
                    f"Prompt version {prompt_id}@{prompt_version} already exists and is immutable"
                )
            existing_handle = self._records_by_handle.get(record.handle)
            if existing_handle is not None:
                raise PromptIntegrityError(
                    f"Prompt content handle {record.handle} already registered"
                )
            prior_pin = self._pins.get(prompt_id)
            prior_record = versions.get(prior_pin) if prior_pin else None
            versions[prompt_version] = record
            self._records_by_handle[record.handle] = record
            self._prior_approved_handles.setdefault(prompt_id, set())
            self._append_audit_locked(
                action="register_draft",
                prompt_id=prompt_id,
                from_record=prior_record,
                to_record=record,
                from_state=None,
                actor=actor,
                reason=reason,
            )
            return record

    def approve(
        self,
        prompt_id: str,
        version_or_handle: str,
        *,
        actor: str = "system",
        reason: str = "",
    ) -> PromptVersionRecord:
        """Verify and promote a draft/prior version to active ``approved`` state."""
        with self._lock:
            target = self._resolve_target_locked(prompt_id, version_or_handle)
            prior_pin = self._pins.get(prompt_id)
            prior_record = (
                self._records_by_id[prompt_id].get(prior_pin) if prior_pin else None
            )
            from_state = target.approval_state
            if (
                prior_record is not None
                and prior_record.handle != target.handle
                and prior_record.approval_state == PromptApprovalState.APPROVED.value
            ):
                self._replace_record_state_locked(
                    prior_record, PromptApprovalState.SUPERSEDED
                )
            approved = self._replace_record_state_locked(
                target, PromptApprovalState.APPROVED
            )
            self._prior_approved_handles.setdefault(prompt_id, set()).add(
                approved.handle
            )
            self._pins[prompt_id] = approved.prompt_version
            self._append_audit_locked(
                action="approve",
                prompt_id=prompt_id,
                from_record=prior_record,
                to_record=approved,
                from_state=from_state,
                actor=actor,
                reason=reason,
            )
            return approved

    def rollback(
        self,
        prompt_id: str,
        target_version_or_handle: str,
        *,
        actor: str = "system",
        reason: str = "",
    ) -> PromptVersionRecord:
        """Atomically roll back active pin to a previously approved immutable handle."""
        with self._lock:
            target = self._resolve_target_locked(prompt_id, target_version_or_handle)
            approved_history = self._prior_approved_handles.get(prompt_id, set())
            if target.handle not in approved_history:
                raise PromptIntegrityError(
                    f"Cannot roll back {prompt_id!r} to unapproved handle {target.handle!r}"
                )
            prior_pin = self._pins.get(prompt_id)
            prior_record = (
                self._records_by_id[prompt_id].get(prior_pin) if prior_pin else None
            )
            from_state = target.approval_state
            if prior_record is not None and prior_record.handle != target.handle:
                self._replace_record_state_locked(
                    prior_record, PromptApprovalState.ROLLED_BACK
                )
            restored = self._replace_record_state_locked(
                target, PromptApprovalState.APPROVED
            )
            self._pins[prompt_id] = restored.prompt_version
            self._append_audit_locked(
                action="rollback",
                prompt_id=prompt_id,
                from_record=prior_record,
                to_record=restored,
                from_state=from_state,
                actor=actor,
                reason=reason,
            )
            return restored

    def audit_trail(self, prompt_id: str | None = None) -> tuple[PromptAuditEntry, ...]:
        """Return an immutable snapshot of the append-only prompt diff audit trail."""
        with self._lock:
            if prompt_id is None:
                return tuple(self._audit_log)
            return tuple(
                entry for entry in self._audit_log if entry.prompt_id == prompt_id
            )

    def get_active(self, prompt_id: str) -> PromptVersionRecord:
        return self.get(prompt_id)

    def trace_metadata(
        self, prompt_id: str, version: str | None = None
    ) -> dict[str, str]:
        return self.get(prompt_id, version).trace_metadata()

    @staticmethod
    def _load_json_object(path: Path, *, label: str) -> dict[str, Any]:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise PromptRegistryError(f"Failed to read {label} at {path}") from exc
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise PromptIntegrityError(f"Invalid JSON in {label} at {path}") from exc
        if not isinstance(data, dict):
            raise PromptIntegrityError(f"{label} at {path} must be a JSON object")
        return data


_registry_lock = threading.Lock()
_cached_registry: PromptVersionRegistry | None = None


def get_prompt_registry(*, reload: bool = False) -> PromptVersionRegistry:
    """Return the process-local immutable prompt registry (reloading on demand)."""
    global _cached_registry
    with _registry_lock:
        if reload or _cached_registry is None:
            _cached_registry = PromptVersionRegistry()
        return _cached_registry
