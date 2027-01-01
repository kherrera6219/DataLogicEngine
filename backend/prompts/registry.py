"""Immutable SHA-256-verified prompt version registry with local rollback pins."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass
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


class PromptRegistryError(RuntimeError):
    """Base error for prompt manifest loading, lookup, or integrity failures."""


class PromptIntegrityError(PromptRegistryError):
    """Raised when a prompt version fails SHA-256 verification or schema checks."""


class PromptNotFoundError(PromptRegistryError):
    """Raised when a requested prompt ID or pinned version does not exist."""


def compute_prompt_sha256(content: str) -> str:
    """Return the canonical lowercase UTF-8 SHA-256 hex digest for prompt text."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PromptVersionRecord:
    """One immutable, SHA-256-fingerprinted prompt version."""

    prompt_id: str
    prompt_version: str
    content: str
    sha256: str
    description: str = ""
    created_at: str = ""

    def __post_init__(self) -> None:
        self.verify()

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
                record = PromptVersionRecord(
                    prompt_id=prompt_id,
                    prompt_version=version,
                    content=entry.get("content", ""),
                    sha256=entry.get("sha256", ""),
                    description=str(entry.get("description") or ""),
                    created_at=str(entry.get("created_at") or ""),
                )
                version_map[version] = record
            records[prompt_id] = MappingProxyType(version_map)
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

        self._records: Mapping[str, Mapping[str, PromptVersionRecord]] = (
            MappingProxyType(records)
        )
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
            if prompt_id not in self._records:
                raise PromptNotFoundError(
                    f"Pinned prompt_id {prompt_id!r} is not in the manifest"
                )
            if version not in self._records[prompt_id]:
                raise PromptNotFoundError(
                    f"Pinned version {version!r} does not exist for prompt {prompt_id!r}"
                )

        self._pinned_versions: Mapping[str, str] = MappingProxyType(resolved_pins)

    @property
    def schema_version(self) -> str:
        return self._schema_version

    @property
    def pinned_versions(self) -> Mapping[str, str]:
        return self._pinned_versions

    def list_prompt_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._records))

    def list_versions(self, prompt_id: str) -> tuple[str, ...]:
        versions = self._records.get(prompt_id)
        if versions is None:
            raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
        return tuple(sorted(versions))

    def active_version(self, prompt_id: str) -> str:
        version = self._pinned_versions.get(prompt_id)
        if version is None:
            raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
        return version

    def get(self, prompt_id: str, version: str | None = None) -> PromptVersionRecord:
        versions = self._records.get(prompt_id)
        if versions is None:
            raise PromptNotFoundError(f"Unknown prompt_id: {prompt_id!r}")
        selected = version if version is not None else self._pinned_versions[prompt_id]
        record = versions.get(selected)
        if record is None:
            raise PromptNotFoundError(
                f"Version {selected!r} not found for prompt {prompt_id!r}"
            )
        record.verify()
        return record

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
