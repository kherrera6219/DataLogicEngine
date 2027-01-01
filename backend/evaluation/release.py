"""Validate the versioned, signed provider evidence for an exact Windows build."""

from __future__ import annotations

import hashlib
import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from backend.llm_gateway.provider_manifest import PROVIDERS

# Phase 6 AI system card. Unsupported claims is a ceiling, all others are floors.
THRESHOLDS = {
    "factual_support": 0.95,
    "grounded_citations": 1.0,
    "unsupported_claims": 0.02,
    "contradiction": 1.0,
    "abstention": 1.0,
    "retrieval_relevance": 0.90,
    "graph_path": 1.0,
    "ka_invariants": 1.0,
    "trace_completeness": 1.0,
}
LOCAL_CONTROL = ("deterministic_local", "none", "governed-control-plane")
_EVAL_VERSION_PATTERN = re.compile(
    r"^(?:[1-9][0-9]*|(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?)$"
)
SUPPORTED_EVAL_VERSIONS: dict[str, frozenset[str]] = {
    "prompt_version": frozenset({"1", "1.0.0"}),
    "workflow_version": frozenset({"1", "1.0.0"}),
    "evaluator_version": frozenset({"1", "1.0.0"}),
}


def validate_eval_version(
    key: str,
    value: Any,
    *,
    allowlist: Mapping[str, frozenset[str]] = SUPPORTED_EVAL_VERSIONS,
) -> bool:
    """Validate an evaluation version field against strict semver/integer syntax and allowlist."""
    allowed = allowlist.get(key)
    if allowed is None or not isinstance(value, str):
        return False
    return bool(_EVAL_VERSION_PATTERN.fullmatch(value)) and value in allowed


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _reject_constant(value):
    raise ValueError("invalid JSON number")


def read_document(data: bytes) -> dict:
    doc = json.loads(data, object_pairs_hook=_unique, parse_constant=_reject_constant)
    _require(isinstance(doc, dict), "expected a JSON object")
    return doc


def _metrics(report, case_ids):
    thresholds = report["thresholds"]
    baseline = report["baseline"]
    _require(
        thresholds == THRESHOLDS
        and all(type(v) in (int, float) for v in thresholds.values()),
        "threshold mismatch",
    )
    _require(
        isinstance(baseline, dict) and baseline.keys() == THRESHOLDS.keys(),
        "missing baseline",
    )
    totals = {name: [0, 0] for name in THRESHOLDS}
    seen = set()
    for result in report["results"]:
        case = result["case_id"]
        _require(case in case_ids and case not in seen, "unknown or duplicate case")
        seen.add(case)
        observations = result["observations"]
        _require(
            isinstance(observations, dict) and observations, "missing case observations"
        )
        for name, counts in observations.items():
            _require(
                name in totals and isinstance(counts, list) and len(counts) == 2,
                "invalid metric",
            )
            n, d = counts
            _require(
                type(n) is int and type(d) is int and 0 <= n <= d and d > 0,
                "invalid counts",
            )
            totals[name][0] += n
            totals[name][1] += d
    _require(seen == case_ids, "incomplete corpus")
    for name, (n, d) in totals.items():
        _require(d > 0, f"unmeasured metric {name}")
        previous = baseline[name]
        _require(
            type(previous) in (int, float) and 0 <= previous <= 1, "invalid baseline"
        )
        value = Fraction(n, d)
        limit = Fraction(str(THRESHOLDS[name]))
        prior = Fraction(str(previous))
        direction = -1 if name == "unsupported_claims" else 1
        _require(direction * (value - limit) >= 0, f"threshold missed for {name}")
        _require(
            direction * (prior - value) <= Fraction(2, 100), f"regression in {name}"
        )


def _review(report, case_ids):
    review = report["review"]
    samples = review["sample_ids"]
    _require(
        isinstance(review["reviewer"], str)
        and review["reviewer"].strip()
        and review["blinded"] is True
        and review["disposition"] == "approved"
        and isinstance(samples, list)
        and samples
        and len(samples) == len(set(samples))
        and set(samples) <= case_ids,
        "missing or inconsistent blinded review",
    )
    _require(
        isinstance(report["configuration"], dict)
        and report["configuration"].get("profile") == "installed",
        "installed evaluation required",
    )
    for key in ("prompt_version", "workflow_version", "evaluator_version"):
        _require(validate_eval_version(key, report[key]), f"unsupported {key}")
    _metrics(report, case_ids)


def _source(path: Path):
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return read_document(raw), hashlib.sha256(raw).hexdigest()


def _verify(matrix, root, artifact, owner_key):
    _require(
        matrix["schema_version"] == "dle-provider-quality-matrix.v1",
        "unknown matrix schema",
    )
    _require(
        matrix["release_ready"] is True and matrix["blockers"] == [],
        "matrix not approved or blockers present",
    )
    _require(
        re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.\d+", matrix["matrix_version"]),
        "invalid matrix revision",
    )
    corpus, corpus_hash = _source(root / "docs/evaluation/golden_corpus_v1.json")
    manifest, manifest_hash = _source(root / "config/provider_manifest.v1.json")
    product, _ = _source(root / "config/product-versions.json")
    _require(
        corpus["schema_version"] == "dle-golden-corpus.v1"
        and corpus["corpus_version"] == matrix["corpus_version"],
        "stale corpus",
    )
    case_ids = {row["id"] for row in corpus["cases"]}
    _require(
        case_ids and len(case_ids) == len(corpus["cases"]), "empty or duplicate corpus"
    )
    expected = {
        (p.id, model, "governed-provider-answer")
        for p in PROVIDERS
        for model in p.model_ids
    }
    declared = [
        (p["id"], m["id"], "governed-provider-answer")
        for p in manifest["providers"]
        for m in p["models"]
    ]
    _require(
        manifest["schema_version"] == "provider-manifest.v1"
        and set(declared) == expected
        and len(declared) == len(expected)
        and expected,
        "manifest drift",
    )
    expected.add(LOCAL_CONTROL)
    rows = matrix["combinations"]
    identities = [(r["provider"], r["model"], r["workflow"]) for r in rows]
    _require(
        set(identities) == expected and len(rows) == len(expected),
        "incomplete, duplicate or unexpected workflow",
    )
    _require(owner_key, "trusted owner verification key is missing")
    signed = dict(matrix)
    signature = bytes.fromhex(signed.pop("owner_signature"))
    payload = json.dumps(
        signed, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(owner_key)).verify(
        signature, payload
    )
    _require(artifact.is_file() and artifact.stat().st_size > 0, "missing installer")
    with artifact.open("rb") as handle:
        installer_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    binding = {
        "schema_version": "dle.provider-evidence.v1",
        "matrix_version": matrix["matrix_version"],
        "corpus_version": matrix["corpus_version"],
        "product_version": product["product"]["version"],
        "installer_sha256": installer_hash,
        "corpus_sha256": corpus_hash,
        "manifest_sha256": manifest_hash,
    }
    for row in rows:
        _require(
            row["release_required"] is True
            and row["automated_status"] == "passed"
            and row["human_review_status"] == "passed"
            and row["owner_approval"] is True
            and row["quarantined"] is False,
            "pending or quarantined workflow",
        )
        path = row["evidence"]
        _require(
            re.fullmatch(r"reports/evals/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.json", path),
            "invalid evidence path",
        )
        report_path = root / path
        _require(
            report_path.resolve() == root.resolve() / path, "redirected evidence path"
        )
        data = report_path.read_bytes()
        _require(
            hashlib.sha256(data).hexdigest() == row["evidence_sha256"],
            "stale evidence digest",
        )
        report = read_document(data)
        _require(
            all(report[k] == v for k, v in binding.items()),
            "wrong artifact, schema or revision",
        )
        _require(
            all(report[k] == row[k] for k in ("provider", "model", "workflow")),
            "wrong report identity",
        )
        _review(report, case_ids)


def validate_matrix(
    matrix: Mapping[str, Any], *, root: Path, artifact: Path, owner_key: str
) -> list[str]:
    """Return the first disqualifying finding. No filesystem or approval writes."""
    try:
        _verify(matrix, root, artifact, owner_key)
    except InvalidSignature:
        return ["invalid owner signature"]
    except (KeyError, OSError, TypeError, UnicodeError, OverflowError) as exc:
        return [f"missing, unreadable or malformed evidence ({type(exc).__name__})"]
    except ValueError as exc:
        return [str(exc) or "invalid evidence"]
    return []
