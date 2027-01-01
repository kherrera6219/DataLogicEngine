"""UP-7.6 claim-to-artifact verifier for US_PRODUCT_SECURITY_PACKAGE.md.

Ensures every markdown link and repo-relative code path cited in
``docs/compliance/US_PRODUCT_SECURITY_PACKAGE.md`` resolves to an existing file
in the repository.
"""

from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
SECURITY_PACKAGE = ROOT / "docs" / "compliance" / "US_PRODUCT_SECURITY_PACKAGE.md"

_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")

# Repo-root prefixes treated as verifiable repository paths when cited in backticks.
_REPO_PREFIXES = (
    ".github/",
    ".well-known/",
    "backend/",
    "config/",
    "core/",
    "deploy/",
    "docs/",
    "frontend/",
    "policies/",
    "reports/",
    "scripts/",
    "tests/",
)
_ROOT_FILES = frozenset({"SECURITY.md", "security.txt", "README.md", "CHANGELOG.md"})


def _extract_markdown_links(text: str) -> list[str]:
    links: list[str] = []
    for target in _LINK_RE.findall(text):
        cleaned = target.strip()
        if not cleaned or cleaned.startswith(("http://", "https://", "mailto:", "#")):
            continue
        links.append(cleaned)
    return sorted(set(links))


def _extract_backtick_repo_paths(text: str) -> list[str]:
    paths: set[str] = set()
    for token in _BACKTICK_RE.findall(text):
        cleaned = token.strip()
        if not cleaned or any(ch in cleaned for ch in (" ", "*", "<", ">", "..")):
            continue
        if cleaned in _ROOT_FILES:
            paths.add(cleaned)
        elif cleaned.startswith(_REPO_PREFIXES):
            paths.add(cleaned)
    return sorted(paths)


def test_security_package_exists_and_cites_artifacts():
    assert SECURITY_PACKAGE.is_file(), f"Missing {SECURITY_PACKAGE}"
    text = SECURITY_PACKAGE.read_text(encoding="utf-8")
    links = _extract_markdown_links(text)
    code_paths = _extract_backtick_repo_paths(text)
    assert links, "Expected markdown links in US_PRODUCT_SECURITY_PACKAGE.md"
    assert code_paths, "Expected cited repo paths in US_PRODUCT_SECURITY_PACKAGE.md"


def test_every_markdown_link_in_security_package_resolves():
    text = SECURITY_PACKAGE.read_text(encoding="utf-8")
    missing: list[str] = []
    for raw_link in _extract_markdown_links(text):
        resolved = (SECURITY_PACKAGE.parent / raw_link).resolve()
        try:
            resolved.relative_to(ROOT.resolve())
        except ValueError:
            missing.append(f"escapes_repo:{raw_link}")
            continue
        if not resolved.exists():
            missing.append(raw_link)
    assert not missing, f"Broken markdown links in {SECURITY_PACKAGE}: {missing}"


def test_every_backtick_repo_path_in_security_package_exists():
    text = SECURITY_PACKAGE.read_text(encoding="utf-8")
    missing: list[str] = []
    for rel_path in _extract_backtick_repo_paths(text):
        target = (ROOT / rel_path).resolve()
        if not target.exists():
            missing.append(rel_path)
    assert not missing, f"Missing cited repo artifacts in {SECURITY_PACKAGE}: {missing}"


def test_security_package_preserves_honest_open_gate_markers():
    text = SECURITY_PACKAGE.read_text(encoding="utf-8")
    for marker in (
        "release_blocked",
        "pending_counsel_signoff",
        "human_gate: true",
        "NOT FIPS 140-3 validated",
        "Ed25519",
    ):
        assert marker in text, f"Missing required honesty marker: {marker}"
