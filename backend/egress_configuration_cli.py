"""Print the effective model egress configuration as JSON (CR-B6).

Usage::

    python -m backend.egress_configuration_cli
    DataLogicEngine backend executable: --print-egress-configuration

The command builds the application without starting its runtime, reads the
active model providers from the application database and prints the same
report as ``GET /api/v1/admin/gateway/egress-configuration``. It makes no
network request. When the provider records cannot be read, it prints an error
to stderr and exits with status 2 instead of printing a partial report.

The report reflects this command's environment. The endpoint on a running
instance reflects that process's environment; read the endpoint when the two
may differ.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from typing import Any, TextIO

EXIT_OK = 0
EXIT_UNAVAILABLE = 2

FLAG = "--print-egress-configuration"


def _default_app_factory() -> Any:
    from app import create_app

    return create_app(start_runtime=False)


def run(
    argv: Sequence[str] | None = None,
    *,
    app_factory: Callable[[], Any] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Print the report and return the process exit status."""
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args != [FLAG]:
        err.write(f"usage: {FLAG}\n")
        return EXIT_UNAVAILABLE

    from sqlalchemy.exc import SQLAlchemyError

    from backend.llm_gateway.egress_configuration import (
        build_effective_egress_configuration,
    )

    app = (app_factory or _default_app_factory)()
    audit_enabled = app.config.get("DLE_EXPERIMENTAL_EGRESS_AUDIT", False)
    if not isinstance(audit_enabled, bool):
        err.write("Egress configuration is unavailable: invalid audit configuration\n")
        return EXIT_UNAVAILABLE
    try:
        with app.app_context():
            from models import LLMProvider

            records = (
                LLMProvider.query.filter_by(is_active=True)
                .order_by(LLMProvider.priority)
                .all()
            )
            report = build_effective_egress_configuration(
                records, egress_audit_enabled=audit_enabled
            )
    except SQLAlchemyError as exc:
        err.write(
            "Egress configuration is unavailable: the provider records could not be "
            f"read ({type(exc).__name__}). Start the application or read "
            "/api/v1/admin/gateway/egress-configuration on the running instance.\n"
        )
        return EXIT_UNAVAILABLE
    report["source"] = "cli"
    out.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(run())
