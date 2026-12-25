"""G09. Run the existing ledger concurrency contracts against private PostgreSQL.

Invoke explicitly via python -m pytest scripts/verify_stage3_postgres.py -v -rE.
The caller supplies no connection settings. Each case owns a fresh cluster.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

import pytest
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import scoped_session, sessionmaker

from models import ExternalAPIKey, LLMProvider, LLMProviderUsage, User
from tests.governed_execution.test_stage3_interruption import (
    test_bad_forecast_never_creates_a_hold_under_cap as test_bad_forecast_never_creates_a_hold_under_cap,
    test_parallel_sessions_cannot_double_spend as test_parallel_sessions_cannot_double_spend,
    test_unknown_history_blocks_a_priced_call_under_cap as test_unknown_history_blocks_a_priced_call_under_cap,
)
from tests.governed_execution.test_stage3_reconciliation import (
    test_concurrent_receipts_have_one_winner as test_concurrent_receipts_have_one_winner,
)


@pytest.fixture
def ledger(monkeypatch):
    # No incoming DSN, client settings, shared server, or TCP listener.
    for name in list(os.environ):
        if name.startswith("PG"):
            monkeypatch.delenv(name)
    for window in ("SESSION", "DAY", "MONTH"):
        monkeypatch.setenv(f"AI_PROVIDER_CALLS_PER_{window}", "100")
    for window in ("DAY", "MONTH"):
        monkeypatch.setenv(f"AI_PROVIDER_TOKENS_PER_{window}", "1000000")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)

    binaries = Path(
        subprocess.check_output(["pg_config", "--bindir"], text=True).strip()
    )
    with tempfile.TemporaryDirectory(prefix="dle-g09-", dir="/tmp") as directory:
        root = Path(directory)
        cluster = root / "cluster"
        subprocess.run(
            [
                binaries / "initdb",
                "-D",
                cluster,
                "--auth-local=peer",
                "--auth-host=reject",
                "--encoding=UTF8",
                "--no-locale",
            ],
            check=True,
            timeout=60,
        )
        # Write the socket restriction before the first server start.
        with (cluster / "postgresql.conf").open("a", encoding="utf-8") as config:
            config.write(
                "\nlisten_addresses = ''\n"
                f"unix_socket_directories = '{root}'\n"
                "unix_socket_permissions = 0700\n"
                "lock_timeout = '6s'\n"
                "statement_timeout = '15s'\n"
            )
        control = [binaries / "pg_ctl", "-D", cluster, "-w", "-t", "40"]
        try:
            subprocess.run(
                [*control, "-l", root / "postgres.log", "start"], check=True, timeout=50
            )
            engine = create_engine(
                URL.create(
                    "postgresql+psycopg2",
                    database="postgres",
                    query={"host": str(root)},
                ),
                connect_args={"connect_timeout": 5},
            )
            sessions = scoped_session(sessionmaker(bind=engine))
            try:
                with engine.begin() as conn:
                    assert (
                        conn.exec_driver_sql("SHOW listen_addresses").scalar_one() == ""
                    )
                    assert (
                        conn.exec_driver_sql("SELECT inet_server_addr()").scalar_one()
                        is None
                    )
                    assert conn.exec_driver_sql(
                        "SHOW data_directory"
                    ).scalar_one() == str(cluster)
                    print(
                        "PostgreSQL",
                        conn.exec_driver_sql("SHOW server_version").scalar_one(),
                    )
                    tables = [
                        m.__table__
                        for m in (User, ExternalAPIKey, LLMProvider, LLMProviderUsage)
                    ]
                    LLMProviderUsage.metadata.create_all(bind=conn, tables=tables)
                yield sessions
            finally:
                sessions.remove()
                engine.dispose()
        finally:
            if (cluster / "postmaster.pid").is_file():
                subprocess.run([*control, "-m", "fast", "stop"], check=True, timeout=50)
