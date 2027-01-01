"""Validate and publish the repository's controlled documentation collection."""

from __future__ import annotations

import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote

if __package__:
    from . import generate_documentation_authority as authority
    from . import generate_documentation_portal as portal
    from . import verify_doc_authority, verify_docs_references
else:
    import generate_documentation_authority as authority
    import generate_documentation_portal as portal
    import verify_doc_authority
    import verify_docs_references

ROOT = authority.ROOT
REGISTER = authority.DEFAULT_CONFIG
COMPAT = ROOT / "config/documentation-authority.json"
VERSION = ROOT / "docs/DOCS_VERSION.json"
VIEWS = {
    "DLE-00-003": "docs/document-register.json",
    "DLE-00-004": "docs/MASTER_INDEX.md",
    "DLE-00-005": "docs/DOCUMENTATION_CHANGELOG.md",
    "DLE-00-006": "docs/README.md",
    "DLE-00-007": "docs/DOCS_VERSION.json",
    "DLE-00-008": "config/documentation-authority.json",
    "DLE-04-002": "docs/atlas/index.html",
    "DLE-90-002": "docs/DOCUMENTATION_BOM.md",
    "DLE-90-003": "docs/DOCUMENTATION_CROSSWALK.md",
}
PRIMARY = {
    "Choose a task": "DLE-00-002",
    "Install or evaluate": "DLE-USER-002",
    "Review an answer": "DLE-USER-001",
    "Operate the system": "DLE-USER-003",
    "Troubleshoot": "DLE-USER-004",
    "Integrate a client": "DLE-ENG-003",
    "Understand the architecture": "DLE-ENG-001",
    "Compare execution paths": "DLE-04-001",
    "Assess security": "DLE-ENG-004",
    "Check release readiness": "DLE-ASR-008",
    "Maintain documentation": "DLE-00-001",
}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key}")
        result[key] = value
    return result


def read(raw):
    return json.loads(raw, object_pairs_hook=unique)


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def revision_record(entry):
    """Bind metadata and content without duplicating the entire catalog."""
    return {
        "path": entry["path"],
        "title": entry["title"],
        "revision": entry["revision"],
        "fingerprint": hashlib.sha256(encode(entry).encode()).hexdigest(),
    }


def digest(path):
    content = path.read_bytes()
    if path.suffix.lower() in {".md", ".txt", ".json", ".yaml", ".csv"}:
        content = content.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def version(value):
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value):
        raise ValueError(f"Invalid revision {value}")
    return tuple(map(int, value.split(".")))


def release(value):
    if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.[1-9]\d*", value):
        raise ValueError(f"Invalid collection release {value}")
    day, number = value.rsplit(".", 1)
    return date.fromisoformat(day.replace(".", "-")), int(number)


def link(entry):
    path = entry["path"]
    target = path[5:] if path.startswith("docs/") else "../" + path
    label = (
        entry["title"]
        .replace("|", "&#124;")
        .replace("[", "&#91;")
        .replace("]", "&#93;")
    )
    return f"[{label}]({quote(target)})"


def heading(data, key):
    entry = data["documents"][key]
    return [
        f"# {entry['title']}",
        "",
        "## Document control",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Document ID | {key} |",
        f"| Title | {entry['title']} |",
        f"| Document version | v{entry['revision']} |",
        f"| Last updated | {entry['last_updated']} |",
        f"| Status | {entry['status']} |",
        f"| Owner | {entry['owner']} |",
        "| Audience | Readers, maintainers and reviewers |",
        f"| Product version | {data['product_version']} |",
        f"| Collection release | {data['collection_release']} |",
        "",
        "Generated from the [document register](document-register.json).",
        "",
    ]


def index(data):
    docs = data["documents"]
    lines = heading(data, "DLE-00-004")
    lines += [
        "Start with the [Handbook](HANDBOOK.md) for a task. Use this index",
        "to find a document by title or permanent ID. Review describes the",
        "document. Assurance describes the scope of the underlying evidence.",
        "",
        "## Primary references by topic",
        "",
    ]
    lines.extend(f"- {topic} · {link(docs[key])}" for topic, key in PRIMARY.items())
    lines += ["", "## Sections", ""]
    for number, name in sorted(data["sections"].items()):
        lines.append(f"- [{number} · {name}](#section-{number})")
    for number, name in sorted(data["sections"].items()):
        lines += [
            "",
            f"## Section {number}",
            "",
            name,
            "",
            "| ID | Title | Revision | Review | Owner | Assurance | Kind |",
            "|---|---|---|---|---|---|---|",
        ]
        for key, entry in sorted(docs.items()):
            if entry["section"] == number:
                lines.append(
                    f"| {key} | {link(entry)} | {entry['revision']} | "
                    f"{entry['status']} | {entry['owner']} | "
                    f"{entry.get('assurance_status', '—')} | {entry['kind']} |"
                )
    return "\n".join(lines) + "\n"


def changelog(data):
    lines = heading(data, "DLE-00-005")
    lines.extend(
        ["See the [application changelog](../CHANGELOG.md) for product changes.", ""]
    )
    for item in reversed(data["history"]):
        lines.extend(
            [
                f"## {item['release']} · Application {item['product_version']}",
                "",
                item["note"],
                "",
                "| ID | Revision | Title |",
                "|---|---|---|",
            ]
        )
        for key, record in sorted(item["changes"].items()):
            lines.append(f"| {key} | {record['revision']} | {record['title']} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def atlas(data):
    """Project only reviewed synthetic observations into the offline explorer."""
    page = data["documents"]["DLE-04-002"]
    report_path = ROOT / "reports/evals/stage4-preflight.json"
    corpus_path = "docs/evaluation/golden_corpus_v1.json"
    if digest(report_path) != page["report_sha256_lf"]:
        raise ValueError("Review the changed atlas evidence before publishing")
    report = read(report_path.read_bytes())
    corpus = read((ROOT / corpus_path).read_bytes())
    if (
        report["configuration"]["model_endpoint"] != "in-process mock"
        or report["corpus_version"] != corpus["corpus_version"]
        or report["provenance"]["sha256_lf"][corpus_path] != digest(ROOT / corpus_path)
    ):
        raise ValueError("Atlas requires the matching synthetic corpus and mock run")
    inputs = {case["id"]: case for case in corpus["cases"]}
    cases = []
    for case in report["cases"]:
        fixture = inputs.pop(case["id"])
        observed = case["observed"]
        passages = {source["id"]: source["text"] for source in fixture["sources"]}
        sources = {
            source["source_id"]: passages[source["origin"] or source["source_id"]]
            for source in observed["source_provenance"]
        }
        stages = list(
            zip(observed["trace_stages"], observed["stage_statuses"], strict=True)
        )
        cases.append(
            {
                "id": case["id"],
                "question": fixture["input"],
                "sources": sources,
                "stages": stages,
                "measurement": (observed["governance_measurement"] or {}).get("status"),
                **{
                    key: observed[key]
                    for key in (
                        "terminal_action",
                        "answer",
                        "claims",
                        "citations",
                        "failure_stage",
                        "failure_code",
                        "provider_calls",
                        "ka_by_stage",
                        "policy_decisions",
                    )
                },
            }
        )
    if inputs:
        raise ValueError("Missing atlas cases: " + ", ".join(inputs))
    payload = {
        "document": page,
        "product": data["product_version"],
        "release": data["collection_release"],
        "tree": report["provenance"]["git_tree"],
        "corpus": report["corpus_version"],
        "cases": cases,
    }
    template = (ROOT / "scripts/architecture_atlas.html").read_text(encoding="utf-8")
    return template.replace(
        "__ATLAS_DATA__", json.dumps(payload).replace("<", r"\u003c")
    )


def render(data, config, inventory):
    projection = {
        k: v
        for k, v in config.items()
        if k not in {"documents", "product_version", "collection_release"}
    }
    projection["generated_from"] = "docs/document-register.json"
    current = data["documents"]["DLE-00-007"]
    summary = {
        "version": data["collection_release"],
        "updated_at": current["last_updated"],
        "document_version": "v" + current["revision"],
        "owner": current["owner"],
        "policy": "docs/DOCUMENTATION_STANDARDS.md",
        "coverage_matrix": "docs/REQUIREMENTS_TRACEABILITY.md",
        "baseline": "docs/PRODUCT_REQUIREMENTS.md",
        "status": "active",
    }
    return {
        COMPAT: encode(projection),
        VERSION: encode(summary),
        ROOT / "docs/MASTER_INDEX.md": index(data),
        ROOT / "docs/DOCUMENTATION_CHANGELOG.md": changelog(data),
        ROOT / VIEWS["DLE-04-002"]: atlas(data),
        portal.DEFAULT_OUTPUT: portal.render(
            config, portal._load_closure(portal.DEFAULT_CLOSURE)
        ),
        authority.DEFAULT_BOM: authority.render_bom(config),
        authority.DEFAULT_CROSSWALK: authority.render_crosswalk(inventory),
    }


SUBPACKAGE_DOC_PREFIXES = (
    "backend",
    "core",
    "frontend",
    "routes",
    "scripts",
    "sdk",
    "tests",
)
FILE_INVENTORY_PATH = "docs/FILE_INVENTORY.csv"
FORBIDDEN_TEST_ARTIFACTS = ("reports/ingestion/restart.txt",)


def _tracked_files(root: Path = ROOT) -> list[str] | None:
    """Return unquoted git-tracked repository paths, or None if unavailable."""
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z"],
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return sorted(
        item for item in raw.decode("utf-8", errors="ignore").split("\0") if item
    )


def _validate_freshness(
    registered_paths: set[str],
    *,
    root: Path = ROOT,
    tracked: list[str] | None = None,
) -> list[str]:
    """Check subpackage doc registration, FILE_INVENTORY.csv drift, and stray artifacts."""
    errors: list[str] = []
    tracked_files = _tracked_files(root) if tracked is None else tracked
    tracked_set = set(tracked_files) if tracked_files is not None else set()

    for artifact in FORBIDDEN_TEST_ARTIFACTS:
        if (root / artifact).exists() or artifact in tracked_set:
            errors.append(f"Unexpected test artifact {artifact}")

    if tracked_files is None:
        return errors

    for path in tracked_files:
        if (
            path.endswith(".md")
            and path.split("/", 1)[0] in SUBPACKAGE_DOC_PREFIXES
            and path not in registered_paths
        ):
            errors.append(f"Unregistered subpackage doc {path}")

    inventory_file = root / FILE_INVENTORY_PATH
    if not inventory_file.is_file():
        errors.append(f"Missing {FILE_INVENTORY_PATH}")
        return errors

    with inventory_file.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        inventory_paths = {
            row["Path"].replace("\\", "/") for row in reader if row.get("Path")
        }
    missing = sorted(tracked_set - inventory_paths)
    stale = sorted(inventory_paths - tracked_set)
    if missing:
        sample = ", ".join(missing[:5])
        errors.append(
            f"{FILE_INVENTORY_PATH} missing {len(missing)} tracked file(s): {sample}"
        )
    if stale:
        sample = ", ".join(stale[:5])
        errors.append(
            f"{FILE_INVENTORY_PATH} lists {len(stale)} stale file(s): {sample}"
        )
    return errors


def validate(data, previous=None):
    docs = data["documents"]
    paths = set()
    errors = []
    actual = read((ROOT / "config/product-versions.json").read_bytes())["product"][
        "version"
    ]
    if data["product_version"] != actual:
        errors.append("Product version mismatch")
    for key, entry in docs.items():
        path = entry["path"]
        if key != entry["id"] or not re.fullmatch(r"DLE-(?:[A-Z]+|\d{2})-\d{3}", key):
            errors.append(f"Invalid ID {key}")
        if not entry["title"].strip() or not entry["owner"].strip():
            errors.append(f"Missing title or owner {key}")
        if (
            entry["status"] not in authority.REVIEW_STATUSES
            or entry["section"] not in data["sections"]
        ):
            errors.append(f"Invalid status or section {key}")
        version(entry["revision"])
        if (
            date.fromisoformat(entry["last_updated"]).isoformat()
            != entry["last_updated"]
        ):
            errors.append(f"Invalid date {key}")
        if (
            path.casefold() in paths
            or Path(path).is_absolute()
            or ".." in Path(path).parts
        ):
            errors.append(f"Invalid or duplicate path {path}")
        paths.add(path.casefold())
        if key in VIEWS and path != VIEWS[key]:
            errors.append(f"Unexpected generated path {path}")
        if key not in VIEWS and entry.get("sha256") != digest(ROOT / path):
            errors.append(f"Content drift {path}")
        if (
            path.endswith("/README.md")
            and path in data["policy"]["cap_exempt_authoritative_inputs"]
        ):
            header = verify_doc_authority.parse_controlled_header(ROOT / path)
            expected = {
                "Document ID": key,
                "Title": entry["title"],
                "Document version": "v" + entry["revision"],
                "Last updated": entry["last_updated"],
                "Status": entry["status"],
                "Owner": entry["owner"],
            }
            for field, value in expected.items():
                if header.get(field) != value:
                    errors.append(f"{path}: companion header mismatch: {field}")
            if not header.get("Audience"):
                errors.append(f"{path}: missing companion audience")
        for field, reciprocal in (
            ("supersedes", "superseded_by"),
            ("superseded_by", "supersedes"),
        ):
            for other in entry.get(field, []):
                if key == other or key not in docs.get(other, {}).get(reciprocal, []):
                    errors.append(f"Invalid supersession {key} and {other}")
        if entry["status"] == "Canonical":
            review = entry.get("review", {})
            if (
                not review.get("reviewer")
                or not review.get("date")
                or not review.get("evidence")
                or not (ROOT / review["evidence"]).is_file()
                or review.get("sha256") != entry.get("sha256")
            ):
                errors.append(f"Missing current review evidence {key}")
    registered_paths = {entry["path"] for entry in docs.values()}
    missing = set(authority.markdown_paths()) - registered_paths
    errors.extend(f"Unregistered {path}" for path in sorted(missing))
    errors.extend(_validate_freshness(registered_paths))
    if previous and data["history"][: len(previous["history"])] != previous["history"]:
        errors.append("Prior release history changed")
    last = None
    records = {}
    for item in data["history"]:
        current = release(item["release"])
        if last and current <= last:
            errors.append("Collection releases must increase")
        last = current
        for key, record in item["changes"].items():
            if key in records and version(record["revision"]) <= version(
                records[key]["revision"]
            ):
                errors.append(f"Revision did not increase {key}")
            records[key] = record
    if not last or data["history"][-1]["release"] != data["collection_release"]:
        errors.append("Missing current collection release")
    elif data["history"][-1]["product_version"] != actual:
        errors.append("Collection product version mismatch")
    if records != {key: revision_record(entry) for key, entry in docs.items()}:
        errors.append("Register differs from release history")
    return errors


def update(data, args):
    day, _ = release(args.release)
    history = data["history"]
    if history and release(args.release) <= release(history[-1]["release"]):
        raise ValueError("Use a later collection release")
    old = {}
    for item in history:
        old.update(item["changes"])
    changes = {}
    for key, entry in data["documents"].items():
        if Path(entry["path"]).is_absolute() or ".." in Path(entry["path"]).parts:
            raise ValueError(f"Invalid path {entry['path']}")
        if key not in VIEWS:
            entry["sha256"] = digest(ROOT / entry["path"])
        elif key in old:
            major, minor, patch = version(old[key]["revision"])
            entry["revision"] = f"{major}.{minor}.{patch + 1}"
            entry["last_updated"] = day.isoformat()
        if key in old and old[key]["path"] != entry["path"]:
            entry["renamed_from"] = old[key]["path"]
        record = revision_record(entry)
        if record != old.get(key):
            changes[key] = record
    data["collection_release"] = args.release
    history.append(
        {
            "release": args.release,
            "product_version": data["product_version"],
            "note": args.note,
            "changes": changes,
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").add_argument("--base")
    publish = sub.add_parser("update")
    publish.add_argument("--release", required=True)
    publish.add_argument("--note", required=True)
    args = parser.parse_args()
    data = read(REGISTER.read_bytes())
    previous = None
    if args.command == "update":
        update(data, args)
    elif args.base:
        commit = subprocess.check_output(
            [
                "git",
                "rev-parse",
                "--verify",
                "--end-of-options",
                args.base + "^{commit}",
            ],
            cwd=ROOT,
            text=True,
        ).strip()
        path = "docs/document-register.json"
        if subprocess.check_output(["git", "ls-tree", commit, "--", path], cwd=ROOT):
            previous = read(
                subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT)
            )
    errors = validate(data, previous)
    config = authority.project_authority(data)
    inventory = authority.build_inventory(config)
    errors.extend(inventory["unclassified"] + inventory["duplicate_routes"])
    headers = verify_doc_authority.verify(config)
    errors.extend(headers["errors"])
    if (
        len(config["canonical_documents"]) != 32
        or config["max_hand_maintained_canonical_documents"] != 32
    ):
        errors.append("ADR-0011 requires exactly 32 maintained documents")
    if any(v["state"] != "existing" for v in headers["documents"]):
        errors.append("Missing maintained document")
    if not VIEWS.keys() <= data["documents"].keys():
        errors.append("Missing generated document entry")
    if errors:
        raise ValueError("\n".join(errors))
    views = render(data, config, inventory)
    if args.command == "update":
        for path, content in views.items():
            path.write_text(content, encoding="utf-8", newline="\n")
        REGISTER.write_text(encode(data), encoding="utf-8", newline="\n")
    else:
        for path, content in views.items():
            if path.read_text(encoding="utf-8") != content:
                raise ValueError(f"Stale generated view {path.relative_to(ROOT)}")
    print(
        f"{len(data['documents'])} documents · collection {data['collection_release']}"
    )
    return verify_docs_references.main()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
