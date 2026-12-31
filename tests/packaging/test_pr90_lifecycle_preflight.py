"""TST-05. Offline package and retained-file checks without running an installer."""

from dataclasses import asdict
import hashlib
import json
import os

import pytest

from backend.product_version import PRODUCT_VERSION
from backend.runtime.ownership import RuntimeOwnership
from backend.storage.migration_coordinator import (
    MigrationCoordinator,
    MigrationCoordinatorError,
)
from backend.storage.runtime_migrations import MANAGED_STORE_TARGETS
from backend.storage.store_migration_adapters import (
    LocalJsonMemoryMigrationAdapter,
    RetainedConfigurationMigrationAdapter,
)
from backend.storage.uninstall_retention import apply_uninstall_data_choice
from scripts import verify_installer_integrity


@pytest.mark.parametrize(
    "case,expected",
    [
        ("missing", "checksum_presence"),
        ("incomplete", "checksum_format"),
        ("different_build", "checksum_match"),
        ("mixed_versions", "artifact_version"),
    ],
)
def test_package_preflight_rejects_unusable_sets(tmp_path, monkeypatch, case, expected):
    monkeypatch.setattr(
        verify_installer_integrity, "_source_commit", lambda root: "a" * 40
    )
    versions = tmp_path / "config" / "product-versions.json"
    versions.parent.mkdir()
    versions.write_text('{"product":{"version":"1.2.3"}}', encoding="utf-8")
    current = tmp_path / "DataLogicEngine Setup 1.2.3.exe"
    current.write_bytes(b"fixture A")
    sidecar = current.with_suffix(".exe.sha256")
    invalid = current
    if case == "incomplete":
        sidecar.write_text("abc", encoding="ascii")
    elif case == "different_build":
        sidecar.write_text(hashlib.sha256(b"fixture B").hexdigest(), encoding="ascii")
    elif case == "mixed_versions":
        # Both checksums are correct. Only one version is the candidate.
        invalid = tmp_path / "DataLogicEngine Setup 1.2.2.exe"
        invalid.write_bytes(b"fixture B")
        for file in (current, invalid):
            file.with_suffix(".exe.sha256").write_text(
                hashlib.sha256(file.read_bytes()).hexdigest(), encoding="ascii"
            )

    issues, report = verify_installer_integrity.verify_installers(
        tmp_path, require_artifacts=True
    )
    errors = [
        (issue.artifact, issue.check) for issue in issues if issue.severity == "error"
    ]
    assert errors == [(invalid.name, expected)]
    rows = {row["artifact"]: row for row in report["installers"]}
    assert rows[invalid.name]["valid"] is False
    if case == "mixed_versions":
        assert rows[current.name]["valid"] is True
        assert rows[current.name]["sha256"] != rows[invalid.name]["sha256"]


def _local_stores(root):
    adapters = {
        "local_json_memory": LocalJsonMemoryMigrationAdapter(
            root / "databases/memory/memory_graph.json"
        ),
        "retained_configuration": RetainedConfigurationMigrationAdapter(
            root / "config/migration-version.json",
            validators=(lambda: (root / "installation.json").is_file(),),
        ),
    }
    return MigrationCoordinator(
        adapters=adapters,
        target_versions={name: MANAGED_STORE_TARGETS[name] for name in adapters},
        ledger_path=root / "migrations/migration-ledger.json",
        product_version=PRODUCT_VERSION,
    )


@pytest.mark.parametrize("interruption", ["config", "ledger"])
def test_kept_profile_resumes_only_unfinished_local_bootstrap(
    tmp_path, monkeypatch, interruption
):
    monkeypatch.setattr(
        "backend.runtime.ownership.getpass.getuser", lambda: "test-owner"
    )
    monkeypatch.setattr(
        "backend.runtime.ownership.platform.platform", lambda: "fixture"
    )
    root = tmp_path / "profile"
    owner = RuntimeOwnership(root, version=PRODUCT_VERSION)
    prepared = owner.prepare()
    assert not root.exists()
    # Seed only a synthetic identity, without acquiring the Windows lock or setting ACLs.
    root.mkdir()
    owner.identity_path.write_text(json.dumps(asdict(prepared)), encoding="utf-8")
    initial_identity = owner.identity_path.read_bytes()
    stores = _local_stores(root)
    assert all(row["action"] == "bootstrap" for row in stores.assess().values())
    memory = root / "databases/memory/memory_graph.json"
    config = root / "config/migration-version.json"
    target = config if interruption == "config" else stores.ledger_path
    original_replace = os.replace

    def interrupted(source, destination):
        if destination == target:
            raise OSError("interrupted publish")
        return original_replace(source, destination)

    with monkeypatch.context() as fault:
        fault.setattr(os, "replace", interrupted)
        if interruption == "config":
            with pytest.raises(
                MigrationCoordinatorError,
                match="migration_action_failed:retained_configuration",
            ):
                stores.run()
        else:
            with pytest.raises(OSError, match="interrupted publish"):
                stores.run()
    assert not stores.ledger_path.exists() and not list(root.rglob("*.tmp"))
    assert memory.is_file() and config.is_file() == (interruption == "ledger")
    retained = {path: path.read_bytes() for path in (memory, config) if path.exists()}
    outcome = apply_uninstall_data_choice(root, "keep")
    assert outcome["data_retained"] is True
    assert RuntimeOwnership(root, version=PRODUCT_VERSION).prepare() == prepared
    recovered = _local_stores(root).run()
    assert recovered["stores"]["local_json_memory"]["action"] == "current"
    assert recovered["stores"]["retained_configuration"]["action"] == (
        "bootstrap" if interruption == "config" else "current"
    )
    assert recovered["downgrade_automatic"] is False
    assert recovered["coordinated_backup_verified"] is False
    assert json.loads(stores.ledger_path.read_bytes()) == recovered
    assert all(path.read_bytes() == content for path, content in retained.items())
    assert owner.identity_path.read_bytes() == initial_identity


def test_newer_configuration_blocks_even_empty_memory_bootstrap(tmp_path):
    (tmp_path / "installation.json").write_text("{}", encoding="utf-8")
    config = tmp_path / "config/migration-version.json"
    config.parent.mkdir()
    newer = b'{"schema_version":"configuration.v99"}'
    config.write_bytes(newer)
    stores = _local_stores(tmp_path)
    assert stores.assess()["local_json_memory"]["action"] == "bootstrap"
    with pytest.raises(
        MigrationCoordinatorError,
        match="unsupported_data_version:retained_configuration",
    ):
        stores.run()
    assert config.read_bytes() == newer
    assert not (tmp_path / "databases").exists()
    assert not stores.ledger_path.exists()
