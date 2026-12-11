"""Verify the application's stored audit log (CR-C3).

Usage::

    python -m backend.security.audit_verify_cli
    DataLogicEngine backend executable: --verify-audit-log

Builds the application without starting its runtime and opens the audit log
with the same directories and replica setting the runtime uses, then verifies
every stored day: the immutable replica hash chain (when enabled) and every
ordinary record. Prints a JSON summary.

Exit status: 0 verified; 1 a broken link was found (the file, line, event and
reason are printed to stderr); 2 the log could not be read.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from typing import Any, TextIO

EXIT_VERIFIED = 0
EXIT_BROKEN = 1
EXIT_UNAVAILABLE = 2

FLAG = "--verify-audit-log"


def _default_logger_factory() -> Any:
    """Open the running instance's audit log without starting its runtime."""
    from app import create_app, owned_audit_logger_config
    from backend.security.audit_logger import AuditLogger

    runtime = create_app(start_runtime=False).extensions["dle_runtime"]
    return AuditLogger(
        owned_audit_logger_config(runtime.runtime_root), auto_start=False
    )


def run(
    argv: Sequence[str] | None = None,
    *,
    logger_factory: Callable[[], Any] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    from backend.security.audit_logger import AuditChainError

    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args != [FLAG]:
        err.write(f"usage: {FLAG}\n")
        return EXIT_UNAVAILABLE

    audit = (logger_factory or _default_logger_factory)()
    try:
        summary = audit.verify_all()
    except AuditChainError as exc:
        err.write(f"{exc}\n")
        out.write(
            json.dumps(
                {
                    "verified": False,
                    "file": exc.file,
                    "line": exc.line,
                    "event_id": exc.event_id,
                    "reason": exc.reason,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return EXIT_BROKEN
    except OSError as exc:
        err.write(f"Audit log could not be read: {type(exc).__name__}\n")
        return EXIT_UNAVAILABLE
    out.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return EXIT_VERIFIED


if __name__ == "__main__":
    raise SystemExit(run())
