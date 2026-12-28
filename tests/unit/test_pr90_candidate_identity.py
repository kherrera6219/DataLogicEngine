"""QUA-06. Select engineering builds independently of the working tree."""

import hashlib
import json

import pytest

from scripts.generate_documentation_contract_index import main, verify_installer


@pytest.fixture
def registered_build(tmp_path):
    installer = tmp_path / "Example Setup 1.2.3.exe"
    installer.write_bytes(b"fixture")
    candidate = {
        "installer": installer.name,
        "source_commit": "a" * 40,
        "product_version": "1.2.3",
        "size_bytes": 7,
        "sha256": hashlib.sha256(b"fixture").hexdigest(),
        "production_authorized": False,
    }
    register = tmp_path / "docs" / "document-register.json"
    register.parent.mkdir()
    register.write_text(
        json.dumps({"policy": {"current_engineering_candidate": candidate}}),
        encoding="utf-8",
    )
    return installer


def test_check_identifies_the_build_without_approving_it(registered_build, tmp_path):
    result = verify_installer(registered_build, root=tmp_path)
    assert "1.2.3" in result and "a" * 40 in result
    assert hashlib.sha256(b"fixture").hexdigest() in result
    assert "release approval require separate review" in result


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("previous.exe", b"fixture", "registered installer"),
        ("Example Setup 1.2.3.exe", b"short", "size"),
        ("Example Setup 1.2.3.exe", b"another", "SHA-256"),
    ],
)
def test_check_rejects_different_packages_even_with_matching_local_checksums(
    registered_build, tmp_path, name, content, reason
):
    path = registered_build.with_name(name)
    path.write_bytes(content)
    path.with_suffix(".exe.sha256").write_text(hashlib.sha256(content).hexdigest())
    with pytest.raises(ValueError, match=reason):
        verify_installer(path, root=tmp_path)


def test_installer_check_refuses_stale_index_without_overwriting_it(tmp_path, capsys):
    output = tmp_path / "index.md"
    output.write_text("older revision", encoding="utf-8")
    assert (
        main(["--check", "--verify-installer", "absent.exe", "--output", str(output)])
        == 1
    )
    assert "index is stale" in capsys.readouterr().out
    assert output.read_text(encoding="utf-8") == "older revision"
