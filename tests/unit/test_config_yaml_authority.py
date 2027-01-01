"""Unit tests for active config/*.yaml consumer authority checks (UP-3.6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import verify_config_yaml_consumers as verifier

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_current_tree_has_no_orphan_active_config_yamls(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert verifier.find_orphan_active_configs(REPO_ROOT) == []
    exit_code = verifier.main(["--root", str(REPO_ROOT)])
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert "0 orphan active configs" in captured.out


def test_synthetic_orphan_active_yaml_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "core").mkdir()
    orphan = config_dir / "orphan_registry.yaml"
    orphan.write_text("status: active\nowner: nobody\n", encoding="utf-8")

    assert verifier.find_orphan_active_configs(tmp_path) == [orphan]
    exit_code = verifier.main(["--root", str(tmp_path)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "config/orphan_registry.yaml" in captured.err


def test_active_yaml_with_python_consumer_passes(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    backend_dir = tmp_path / "backend"
    config_dir.mkdir()
    backend_dir.mkdir()
    (config_dir / "live_policy.yaml").write_text("status: active\n", encoding="utf-8")
    (backend_dir / "loader.py").write_text(
        'CONFIG_FILE = "config/live_policy.yaml"\n',
        encoding="utf-8",
    )

    assert verifier.find_orphan_active_configs(tmp_path) == []
    assert verifier.main(["--root", str(tmp_path)]) == 0


def test_comment_only_reference_does_not_count_as_consumer(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    core_dir = tmp_path / "core"
    config_dir.mkdir()
    core_dir.mkdir()
    orphan = config_dir / "comment_only.yaml"
    orphan.write_text("status: active\n", encoding="utf-8")
    (core_dir / "module.py").write_text(
        "# Legacy reference to config/comment_only.yaml\nVALUE = 1\n",
        encoding="utf-8",
    )

    assert verifier.find_orphan_active_configs(tmp_path) == [orphan]
    assert verifier.main(["--root", str(tmp_path)]) == 1


def test_non_active_or_unlabeled_yaml_is_ignored(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "deprecated_cfg.yaml").write_text(
        "status: deprecated\n", encoding="utf-8"
    )
    (config_dir / "legacy_axis.yaml").write_text(
        "axis12_location_logic:\n  default_location_context_uid: LOC_COUNTRY_USA\n",
        encoding="utf-8",
    )

    assert verifier.find_orphan_active_configs(tmp_path) == []
    assert verifier.main(["--root", str(tmp_path)]) == 0


def test_malformed_yaml_fails_closed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "broken.yaml").write_text("status: [unterminated\n", encoding="utf-8")

    with pytest.raises(verifier.ConfigYamlAuthorityError, match="broken.yaml"):
        verifier.find_orphan_active_configs(tmp_path)
    assert verifier.main(["--root", str(tmp_path)]) == 1
    assert "broken.yaml" in capsys.readouterr().err
