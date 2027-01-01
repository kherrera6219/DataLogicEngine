# AGENTS.override.md — `tests/`

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-07-017 |
| Title | Test suite agent instructions |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Autonomous coding agents, contributors, and test reviewers |

Overrides the root `AGENTS.md` while working anywhere under `tests/`.

---

## The rule that matters most here

**Never trust a pytest pass count alone — always invoke with `-rE` and confirm the ERROR count is zero.** The historical `CR-A1` baseline (3,068 passed with 40 setup errors from a shared repo-root SQLite file) was remediated by per-test SQLite isolation and nested teardown in `tests/conftest.py`; keeping `-rE` mandatory prevents setup or collection errors from ever hiding behind a passing summary again:

```bash
python -m pytest tests/ --no-cov -q --tb=short -rE
```

Windows is the shipping platform. Linux-only green is not green.

---

## Current fixture isolation (`tests/conftest.py`)

The historical external review reported that `tests/conftest.py` unlinked a
shared repo-root SQLite file while an engine still held it open. Current
`tests/conftest.py` already enforces per-test database isolation:

1. Each `app` fixture creates a unique SQLite file under
   `tmp_path_factory.mktemp("dle-database") / "fixture.sqlite3"` and rebinds
   the SQLAlchemy engine via `monkeypatch.setitem(db.engines, None, engine)`.
2. Fixture teardown drains fixture-owned background workers, removes the
   session, drops tables, and calls `engine.dispose()` on every bound engine
   inside nested `try/finally` blocks.
3. `DLE_RUNTIME_ROOT` is bound to a process-scoped
   `tempfile.TemporaryDirectory(prefix="dle-tests-")` cleaned up on teardown,
   and `pyproject.toml` sets
   `filterwarnings = ["error::pytest.PytestUnraisableExceptionWarning"]`.

Do not revert to a shared repo-root database file or weaken teardown.

**Explicitly forbidden as "fixes":**

- retry loops around `unlink()`
- `ignore_errors=True`
- `try/except PermissionError: pass`
- `os.remove` with a `sleep`

Each makes the error message disappear while leaving tests sharing state — which is worse than the original defect, because it is invisible.

---

## Rules for changing tests

- **Never delete, skip, `xfail`, or weaken a test to make a gate pass.** A removed test is a removed control. This is a stop-and-ask.
- A failing test is a finding until proven otherwise. Determine whether the **test** is wrong or the **code** is wrong, and write the determination down with evidence before changing either.
- If the code is wrong, fix the code in a **separate commit** from any test change, and note it explicitly in the task report.
- Adding a test is always allowed and never needs approval.
- New tests must assert behavior, not implementation. A test that passes because it mirrors the code's current structure catches nothing.

---

## Fixture hygiene going forward

- No shared mutable state at repo root — temp paths only.
- Every resource that can hold an OS handle (DB engines, file handles, sockets, subprocesses) gets explicit teardown.
- Prefer `tmp_path_factory` for session-scoped fixtures over any fixed path.
- `pyproject.toml` enables `filterwarnings = ["error::pytest.PytestUnraisableExceptionWarning"]` — undisposed resources fail the build rather than warn. That is intentional; do not relax it.

---

Task context: `CR-A1`, `CR-A2`, `CR-A3` in `docs/compliance/REMEDIATION_PLAN.md`.
