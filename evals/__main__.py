"""Run the repository-authored regression corpus in a dedicated offline process."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory, NamedTemporaryFile
from unittest.mock import patch

from .scoring import run_cases

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports/evals/stage4-preflight.json"


def _git(*args):
    # After the offline scope exits, Windows can drop empty Git config
    # values from the native environment while os.environ retains them.
    return subprocess.check_output(
        ["git", "-C", str(ROOT), *args], text=True, env=os.environ.copy()
    ).strip()


def _provenance():
    if _git(
        "status",
        "--porcelain",
        "--",
        ".",
        ":(exclude)evals/",
        ":(exclude)reports/evals/",
    ):
        raise RuntimeError(
            "Run the benchmark against clean production and corpus sources"
        )
    files = [
        ROOT / "docs/evaluation/golden_corpus_v1.json",
        ROOT / "docs/evaluation/provider_model_matrix_v1.json",
    ]
    files += sorted((ROOT / "evals").glob("*.py"))
    return {
        "harness_changes": bool(_git("status", "--porcelain", "--", "evals/")),
        "commit": _git("rev-parse", "HEAD"),
        "git_tree": _git("rev-parse", "HEAD^{tree}"),
        "python": platform.python_version(),
        "system": platform.system(),
        "sha256_lf": {
            p.relative_to(ROOT).as_posix(): hashlib.sha256(
                p.read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            for p in files
        },
    }


def _environment(temp):
    allowed = {
        "PATH",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "COMSPEC",
        "WINDIR",
        "PATHEXT",
        "LANG",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for key in (
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "XDG_CACHE_HOME",
    ):
        env[key] = temp
    env.update(
        FLASK_ENV="testing",
        DATABASE_URL="sqlite:///:memory:",
        PYTHON_DOTENV_DISABLED="1",
        PROVIDER_WEB_SEARCH_ENABLED="false",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        ANONYMIZED_TELEMETRY="False",
        DO_NOT_TRACK="1",
        MLFLOW_TRACKING_URI=(Path(temp) / "tracking").as_uri(),
    )
    return env


def _execute():
    from backend.evaluation import load_golden_corpus
    from .execution import execute_case
    from .release_probe import run_release_probe

    corpus = load_golden_corpus()
    cases = run_cases(corpus, execute_case)
    failed = [c["id"] for c in cases if c["failed_checks"]]
    return {
        "schema_version": "dle.synthetic-preflight.v1",
        "corpus_version": corpus["corpus_version"],
        "configuration": {
            "model_endpoint": "in-process mock",
            "response_rule": "first passage in the provider prompt or a fixed unsupported claim",
            "requires_evidence": True,
            "provider_web_search": False,
            "routing": "controlled moderate tier and persona profiles",
            "documents": "synthetic passages with fixed lookup relevance",
            "graph": "SQLite ingestion authority in memory and a local graph query fixture",
            "storage": "in-memory trace and usage readback, no chat session",
            "random_seed": None,
        },
        "summary": {
            "total": len(cases),
            "passed": len(cases) - len(failed),
            "failed": failed,
            "measured_scores": sum(
                c["observed"]["governance_score"] is not None for c in cases
            ),
            "missing_scores": sum(
                c["observed"]["governance_score"] is None for c in cases
            ),
        },
        "cases": cases,
        "provider_evidence": run_release_probe(),
    }


def main() -> int:
    provenance = _provenance()
    with (
        TemporaryDirectory(prefix="dle-synthetic-") as temp,
        patch.dict(os.environ, _environment(temp), clear=True),
    ):
        data = _execute()
    if _provenance() != provenance:
        raise RuntimeError("Source changed during evaluation")
    data["provenance"] = provenance
    output = json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as stream:
        stream.write(output.encode())
    Path(stream.name).replace(OUTPUT)
    print(json.dumps(data["summary"]))
    print(
        f"Release controls: {data['provider_evidence']['status']}. Report: {OUTPUT.relative_to(ROOT)}"
    )
    return int(
        bool(data["summary"]["failed"]) or data["provider_evidence"]["status"] != "pass"
    )


if __name__ == "__main__":
    raise SystemExit(main())
