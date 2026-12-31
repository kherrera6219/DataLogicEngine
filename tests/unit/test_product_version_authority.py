from __future__ import annotations

import json

import pytest

from backend.product_version import (
    CONTRACT_VERSIONS,
    PRODUCT_VERSION,
    VERSION_AUTHORITY_SCHEMA,
    load_version_authority,
)
from scripts import verify_product_versions


def test_checked_in_version_authority_is_valid_and_complete():
    payload = load_version_authority()

    assert payload["schema_version"] == VERSION_AUTHORITY_SCHEMA
    assert PRODUCT_VERSION == "4.6.0"
    assert payload["product"]["windows_file_version"] == "4.6.0.0"
    assert payload["product"]["release_channel"] == "pre-production"
    assert CONTRACT_VERSIONS["data_plane_schema"] == "c7d8e9f0a1b2"
    assert payload["upgrade"]["supported_product_sources"] == [
        "0.1.1",
        "4.3.0",
        "4.4.0",
        "4.4.1",
        "4.4.2",
        "4.4.3",
        "4.4.4",
        "4.4.5",
        "4.4.6",
        "4.5.0",
    ]


def test_invalid_version_authority_fails_closed(tmp_path):
    authority = tmp_path / "product-versions.json"
    authority.write_text(
        json.dumps({"schema_version": VERSION_AUTHORITY_SCHEMA}), encoding="utf-8"
    )

    with pytest.raises(RuntimeError, match="product_version_authority_incomplete"):
        load_version_authority(authority)


def test_release_facing_versions_match_authority():
    checks = verify_product_versions.collect_checks()

    assert checks
    assert all(check.passed for check in checks), [
        check for check in checks if not check.passed
    ]
