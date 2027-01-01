"""Verify active config/*.yaml files have at least one Python consumer."""

from __future__ import annotations

import argparse
import ast
from collections.abc import Mapping, Sequence
from pathlib import Path
import sys
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
CONSUMER_ROOTS = ("backend", "core")


class ConfigYamlAuthorityError(ValueError):
    """Raised when a config YAML file cannot be read or parsed safely."""


def _is_active_status(document: Any) -> bool:
    if not isinstance(document, Mapping):
        return False
    status = document.get("status")
    return isinstance(status, str) and status.strip().lower() == "active"


def _collect_python_string_constants(root: Path) -> tuple[str, ...]:
    constants: list[str] = []
    for folder_name in CONSUMER_ROOTS:
        folder = root / folder_name
        if not folder.is_dir():
            continue
        for py_file in sorted(folder.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            try:
                source = py_file.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise ConfigYamlAuthorityError(
                    f"Unable to read Python consumer candidate {py_file}: {exc}"
                ) from exc
            try:
                tree = ast.parse(source, filename=str(py_file))
            except SyntaxError as exc:
                raise ConfigYamlAuthorityError(
                    f"Unable to parse Python consumer candidate {py_file}: {exc}"
                ) from exc
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    constants.append(node.value)
    return tuple(constants)


def _has_python_consumer(config_path: Path, constants: Sequence[str]) -> bool:
    filename = config_path.name
    stem = config_path.stem
    needles = (filename, f"config/{filename}", f"config\\{filename}", f"config/{stem}")
    return any(needle in value for value in constants for needle in needles)


def inspect_active_config_yamls(
    root: Path = REPO_ROOT,
) -> tuple[list[Path], list[Path]]:
    """Return ``(active_yamls, orphan_active_yamls)`` under ``root/config``."""
    config_dir = root / "config"
    if not config_dir.is_dir():
        return [], []

    yaml_paths = sorted(config_dir.glob("*.yaml"))
    active_yamls: list[Path] = []
    for yaml_path in yaml_paths:
        try:
            raw_text = yaml_path.read_text(encoding="utf-8")
            parsed = yaml.safe_load(raw_text)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ConfigYamlAuthorityError(
                f"Unable to parse config YAML {yaml_path}: {exc}"
            ) from exc
        if _is_active_status(parsed):
            active_yamls.append(yaml_path)

    if not active_yamls:
        return [], []

    constants = _collect_python_string_constants(root)
    orphans = [
        path for path in active_yamls if not _has_python_consumer(path, constants)
    ]
    return active_yamls, orphans


def find_orphan_active_configs(root: Path = REPO_ROOT) -> list[Path]:
    """Return active ``config/*.yaml`` files lacking backend/core consumers."""
    _, orphans = inspect_active_config_yamls(root)
    return orphans


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Fail if any config/*.yaml declares status: active with zero "
            "Python consumers under backend/ or core/."
        )
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root to inspect (defaults to this repository).",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    try:
        active_yamls, orphans = inspect_active_config_yamls(root)
    except ConfigYamlAuthorityError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if orphans:
        print(
            "ERROR: Active config/*.yaml files with zero backend/core Python consumers:",
            file=sys.stderr,
        )
        for path in orphans:
            rel = path.relative_to(root).as_posix()
            print(f"  - {rel}", file=sys.stderr)
        return 1

    print(
        f"OK: Checked {len(active_yamls)} active config/*.yaml file(s) under "
        f"{root.as_posix()}; 0 orphan active configs."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
