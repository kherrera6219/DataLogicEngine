"""Installed observations require actual targets, continuity and a load signal."""

import hashlib
import json
import os
import time

import pytest

from backend.observability import soak


def test_native_sampler_reports_only_disposable_process_identity():
    if os.name == "nt":
        row = soak._windows_process_measurements(os.getpid())
        assert row["parent_pid"] == os.getppid()
        assert row["start_ticks"] > 0
        assert row["rss_bytes"] > 0
        assert row["handle_count"] > 0
        assert row["thread_count"] > 0


def test_installed_observer_binds_process_tree_and_rejects_restart(
    tmp_path, monkeypatch
):
    root = tmp_path / "runtime"
    root.mkdir()
    (root / "installation.json").write_text(
        json.dumps({"installation_id": "unit-install", "version": "4.5.0"})
    )
    (root / "runtime.owner.json").write_text(
        json.dumps(
            {
                "installation_id": "unit-install",
                "product_version": "4.5.0",
                "pid": 50001,
            }
        )
    )
    files = []
    for relative in soak.INSTALLED_IMAGES:
        file = tmp_path / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(relative.encode())
        files.append(
            {"path": relative, "sha256": hashlib.sha256(relative.encode()).hexdigest()}
        )
    inventory = tmp_path / "inventory.json"
    inventory.write_text(
        json.dumps(
            {
                "schema_version": "dle.release-content-inventory.v1",
                "inventories": [{"label": "portable", "files": files}],
            }
        )
    )
    pids = {50001: 50002, 50002: 1, 50003: 50002}
    starts = {50001: 10, 50002: 9, 50003: 11}

    def measurements(pid):
        assert pid != os.getpid()
        return {
            "rss_bytes": 100,
            "thread_count": 2,
            "handle_count": 3,
            "parent_pid": pids[pid],
            "start_ticks": starts[pid],
            "image_path": str(
                tmp_path
                / (
                    soak.INSTALLED_IMAGES[1]
                    if pid == 50001
                    else soak.INSTALLED_IMAGES[0]
                )
            ),
            "child_pids": [child for child, parent in pids.items() if parent == pid],
        }

    monkeypatch.setattr(soak, "_windows_process_measurements", measurements)
    observer = soak.InstalledObserver(root, tmp_path, inventory)
    first = observer.sample()
    assert first["process_id"] == 50001
    assert first["rss_bytes"] == 300
    assert first["child_process_count"] == 2
    assert "image_path" not in json.dumps(first)
    starts[50001] += 1
    with pytest.raises(ValueError, match="target_changed"):
        observer.sample()
    starts[50001] -= 1
    (tmp_path / soak.INSTALLED_IMAGES[1]).write_bytes(b"replacement")
    with pytest.raises(ValueError, match="inventory_mismatch"):
        observer.sample()


def test_insufficient_load_or_sampling_gap_cannot_qualify(tmp_path):
    profile = soak.SoakProfile("stress24", 10, 5, 0, 0, 0, 0, 0)
    samples = [{"elapsed_seconds": i, "workload_total": i} for i in (0, 5, 10)]
    assert soak.continuous_installed_observation(profile, samples)
    assert not soak.continuous_installed_observation(profile, [samples[0], samples[-1]])
    samples[-1]["workload_total"] = 5
    assert not soak.continuous_installed_observation(profile, samples)
    sample = tmp_path / "load.json"
    sample.write_text(
        json.dumps(
            {"backend_pid": 123, "completed_requests": 500, "timestamp": time.time()}
        )
    )
    assert soak.read_load_counter(sample, 123, 5) == 500
    with pytest.raises(ValueError):
        soak.read_load_counter(sample, 124, 5)


def test_boolean_alone_cannot_start_installed_soak(tmp_path, monkeypatch):
    from scripts.run_phase13_soak import main

    monkeypatch.setattr(
        "sys.argv",
        [
            "soak",
            "--installed-application",
            "--profile",
            "idle72",
            "--output",
            str(tmp_path / "no.json"),
        ],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not (tmp_path / "no.json").exists()
