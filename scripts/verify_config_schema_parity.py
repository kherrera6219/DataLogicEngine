#!/usr/bin/env python3
"""Verify configuration schema parity across Settings, .env.template, helper env, and docs."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# Non-config uppercase tokens legitimately referenced in docs/DEPLOYMENT_HARDENING.md.
ALLOWED_DOC_NON_CONFIG_TOKENS = frozenset(
    {
        "DRAINING",  # ApplicationRuntime lifecycle state name
        "SIGALRM",  # POSIX signal name
    }
)

# Forbidden substrings in backend/child_environment.py::_OS_KEYS.
FORBIDDEN_HELPER_ENV_SUBSTRINGS = (
    "SECRET",
    "PASSWORD",
    "TOKEN",
    "API_KEY",
    "DSN",
    "DATABASE_URL",
    "PRIVATE_KEY",
)

# Prohibited .env.template keys that must stay empty.
MUST_STAY_EMPTY_ENV_KEYS = frozenset(
    {
        "SENTRY_DSN",
        "LOG_AGGREGATION_HOST",
        "NEXT_PUBLIC_CDN_URL",
    }
)

# Prohibited .env.template boolean keys that must stay false.
MUST_STAY_FALSE_ENV_KEYS = frozenset(
    {
        "DLE_EXTERNAL_TELEMETRY_ENABLED",
        "NEXT_PUBLIC_EXTERNAL_TELEMETRY_ENABLED",
        "UKG_ENABLE_QUANTUM_SIMULATION",
        "AUTO_CREATE_SCHEMA",
        "FLASK_DEBUG",
    }
)


def _extract_settings_keys(settings_path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(
        settings_path.read_text(encoding="utf-8"), filename=str(settings_path)
    )
    class_attrs: set[str] = set()
    env_keys: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id.isupper()
                ):
                    class_attrs.add(stmt.target.id)
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "getenv"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                env_keys.add(node.args[0].value)
            elif (
                isinstance(node.func, ast.Name)
                and node.func.id
                in {"_env_bool_setting", "_env_int_setting", "_env_float_setting"}
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                env_keys.add(node.args[0].value)

    return class_attrs, env_keys


def _extract_env_template_entries(env_template_path: Path) -> dict[str, str]:
    """Return active (non-commented) values and include commented keys with '' marker."""
    text = env_template_path.read_text(encoding="utf-8")
    entries: dict[str, str] = {}
    for line in text.splitlines():
        active_match = re.match(r"^\s*([A-Z][A-Z0-9_]{2,})=(.*)$", line)
        if active_match:
            key = active_match.group(1)
            raw_val = active_match.group(2).split("#", 1)[0].strip()
            entries[key] = raw_val
            continue
        commented_match = re.match(r"^\s*#\s*([A-Z][A-Z0-9_]{2,})=", line)
        if commented_match:
            key = commented_match.group(1)
            entries.setdefault(key, "")
    return entries


def _extract_child_os_keys(child_env_path: Path) -> set[str]:
    tree = ast.parse(
        child_env_path.read_text(encoding="utf-8"), filename=str(child_env_path)
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "_OS_KEYS":
                    if (
                        isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Name)
                        and node.value.func.id == "frozenset"
                        and node.value.args
                    ):
                        arg = node.value.args[0]
                        if (
                            isinstance(arg, ast.Call)
                            and isinstance(arg.func, ast.Attribute)
                            and arg.func.attr == "split"
                            and isinstance(arg.func.value, ast.Constant)
                            and isinstance(arg.func.value.value, str)
                        ):
                            return {
                                token.upper() for token in arg.func.value.value.split()
                            }
    raise ValueError(f"Could not parse _OS_KEYS from {child_env_path}")


def _extract_doc_config_tokens(doc_path: Path) -> set[str]:
    text = doc_path.read_text(encoding="utf-8")
    return set(re.findall(r"`([A-Z][A-Z0-9_]{2,})(?:=[^`]*)?`", text))


def check_parity(repo_root: Path) -> dict[str, Any]:
    settings_path = repo_root / "backend" / "config" / "settings.py"
    env_template_path = repo_root / ".env.template"
    child_env_path = repo_root / "backend" / "child_environment.py"
    hardening_doc_path = repo_root / "docs" / "DEPLOYMENT_HARDENING.md"

    issues: list[dict[str, str]] = []
    settings_attrs, settings_env = _extract_settings_keys(settings_path)
    env_entries = _extract_env_template_entries(env_template_path)
    child_os_keys = _extract_child_os_keys(child_env_path)
    doc_tokens = _extract_doc_config_tokens(hardening_doc_path)

    known_config_keys = settings_attrs | settings_env | set(env_entries)

    # 1. Helper subprocess environment must never allowlist app config or secret keys.
    leaked_to_helper = sorted(child_os_keys & known_config_keys)
    for key in leaked_to_helper:
        issues.append(
            {
                "check": "child_env_config_leak",
                "key": key,
                "detail": "Application config key is allowlisted in child_environment._OS_KEYS.",
            }
        )

    for key in sorted(child_os_keys):
        if any(sub in key for sub in FORBIDDEN_HELPER_ENV_SUBSTRINGS):
            issues.append(
                {
                    "check": "child_env_secret_pattern",
                    "key": key,
                    "detail": "Secret-like key pattern is forbidden in child_environment._OS_KEYS.",
                }
            )

    # 2. Every config token referenced in DEPLOYMENT_HARDENING.md must exist in schema.
    unknown_doc_tokens = sorted(
        doc_tokens - known_config_keys - ALLOWED_DOC_NON_CONFIG_TOKENS
    )
    for key in unknown_doc_tokens:
        issues.append(
            {
                "check": "doc_unknown_config_key",
                "key": key,
                "detail": "Key referenced in docs/DEPLOYMENT_HARDENING.md is missing from Settings and .env.template.",
            }
        )

    # 3. Egress/safety-critical defaults in .env.template must remain disabled.
    for key in sorted(MUST_STAY_EMPTY_ENV_KEYS):
        if key in env_entries and env_entries[key] != "":
            issues.append(
                {
                    "check": "env_template_prohibited_value",
                    "key": key,
                    "detail": "Prohibited egress key must remain empty in .env.template.",
                }
            )
    for key in sorted(MUST_STAY_FALSE_ENV_KEYS):
        if key in env_entries and env_entries[key].lower() not in {"", "false", "0"}:
            issues.append(
                {
                    "check": "env_template_prohibited_flag",
                    "key": key,
                    "detail": "Prohibited flag must remain false in .env.template.",
                }
            )

    return {
        "schema_version": "dle.config-schema-parity.v1",
        "status": "pass" if not issues else "fail",
        "summary": {
            "settings_class_attrs": len(settings_attrs),
            "settings_env_keys": len(settings_env),
            "env_template_keys": len(env_entries),
            "shared_settings_and_env_keys": len(
                (settings_attrs | settings_env) & set(env_entries)
            ),
            "child_os_keys": len(child_os_keys),
            "doc_tokens_checked": len(doc_tokens),
            "issue_count": len(issues),
        },
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate parity and exit non-zero on any drift.",
    )
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    result = check_parity(args.repo_root.resolve())
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        summary = result["summary"]
        print(
            f"[config-schema-parity] status={result['status']} "
            f"settings={summary['settings_class_attrs']} "
            f"env_template={summary['env_template_keys']} "
            f"shared={summary['shared_settings_and_env_keys']} "
            f"child_os={summary['child_os_keys']} "
            f"doc_tokens={summary['doc_tokens_checked']} "
            f"issues={summary['issue_count']}"
        )
        for issue in result["issues"]:
            print(f"  [{issue['check']}] {issue['key']}: {issue['detail']}")
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
