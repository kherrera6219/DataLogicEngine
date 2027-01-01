# DataLogicEngine deployment hardening: runtime privilege

| Field | Value |
|---|---|
| Document version | v1.2.0 |
| Product version | 4.6.0 |
| Status | qualification_only |
| Owner | Platform Operations |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `backend/security/privilege_check.py`, `backend/security/listener_policy.py`, `frontend/electron-builder.yml`, `frontend/electron/paths.ts` |
| Last reviewed | 2026-12-31 |
| Requirements and evidence | CR-C4 in `docs/compliance/REMEDIATION_PLAN.md`; `tests/security/test_privilege_check.py`; `tests/security/test_bind_address.py` |

This document records the rights DataLogicEngine needs on Windows and the
startup check that warns when it runs with more. It covers the packaged
desktop product only. Legacy container and cloud scripts in the repository are
not shipped and are out of scope.

## Rights by phase

| Phase | Account | Rights needed | Why |
|---|---|---|---|
| Install, upgrade, uninstall | An administrator, through the UAC prompt | Local administrator, once | The NSIS installer is per-machine (`perMachine: true`) and writes under Program Files |
| Data-plane prerequisites | An administrator, once | Local administrator | Enabling Windows Subsystem for Linux and installing Podman are machine-level changes made outside the app |
| Normal operation | The signed-in Windows user | Standard user | See the next section |

There is no Windows service and no service account. The backend is started by
the desktop app as a child process of the signed-in user and stops when the app
closes.

## What a standard user needs at runtime

- **Read and execute** on the install folder under Program Files. The installer
  grants this to Users by default; the app never writes there.
- **Read and write** on the user's own profile folder,
  `%APPDATA%\DataLogicEngine Desktop\runtime` and
  `%APPDATA%\DataLogicEngine Desktop\secrets`. The audit
  log, encryption keys, settings, and app-owned database files live here.
- **Bind a TCP port on loopback.** The listener accepts loopback addresses
  only; any other host is refused at startup, with no override
  (`backend/security/listener_policy.py`). Loopback ports above 1024 need no
  special right.
- **Run rootless Podman containers** for the app-owned Postgres, Redis, Neo4j,
  Chroma, and object store. Their ports are published on 127.0.0.1 only.
- **Outbound HTTPS** to the model endpoints the owner configured, and nothing
  else. See the egress section of the administrator guide.

The app needs no administrator rights, no SeDebugPrivilege, no write access to
Program Files or HKLM, and no inbound firewall rule.

## The startup privilege check

At startup the packaged backend (`main.py`) calls
`backend.security.privilege_check.check_runtime_privilege` before it starts the
runtime. Direct WSGI/runtime entry points calling `create_app(start_runtime=True)`
outside testing also invoke `check_runtime_privilege` before starting the runtime
(`SEC-18`).

- On Windows it asks `IsUserAnAdmin`, which is true only for an elevated token.
  An administrator account running normally under UAC counts as a standard user.
- On Linux and macOS development hosts it checks for effective user ID 0.
- **Elevated:** the backend logs a `SECURITY WARNING` naming this document and
  keeps running. It is a warning, not a refusal, so an owner with a one-off
  reason is not locked out.
- **Unknown:** if the check itself fails, the backend logs a `SECURITY WARNING`
  that names the error. An unknown state is never reported as a standard user.
- **Standard user:** an informational line is logged and nothing else happens.

## Retired and hardened runtime controls

- **OIDC SSO is retired and disabled (fail-closed).** `backend/auth/sso.py`
  keeps exported symbols for import compatibility only. Configuring
  `OIDC_CLIENT_ID` fails closed with `EgressDenied` because identity-provider
  egress is not approved; `login_sso()` and `handle_sso_callback()` do not
  initiate redirects, fetch tokens, or create users.
- **Subprocess environment sanitization (`SEC-14`).** OPA policy evaluation
  (`backend/truth_engine/truth_gate/opa_policy.py`) invokes the OPA binary with
  `env=helper_environment()` so application secrets are not inherited by the
  helper process.
- **Response headers and rate-limit keying (`SEC-15`, `SEC-16`).** `app.py`
  strips `Strict-Transport-Security` on loopback/HTTP responses, tightens
  development `Content-Security-Policy` to remove wildcards and `'unsafe-eval'`,
  and keys Flask-Limiter on `(api_key_hash|session_id, remote_addr)`.
- **PHI-safe support diagnostics (`CR-G9`).** `backend/observability/support_bundle.py`
  and `scripts/generate_support_bundle.py` scrub diagnostics by default via
  `backend/observability/redaction.py`, `PrivacyRedactor`
  (`backend/dataset_exporter/privacy_redactor.py`), and `PIIRedactor`
  (`backend/security/pii_redaction.py`). No Presidio dependency is installed or
  used.
- **Signing & scope clarity (`NN-R2-27`).** Release/evaluation receipt
  verification uses **Ed25519** (`backend/evaluation/release.py`), not ECDSA
  P-256. Conformal-prediction coverage claims and Common Criteria `EAL 1-5`
  terminology are out of scope unless separately contracted and evaluated.
  See `docs/compliance/US_PRODUCT_SECURITY_PACKAGE.md`.

## Loopback WSGI server hardening evaluation (UP-6.1)

The packaged desktop backend runs `werkzeug.serving.make_server` (Werkzeug
`3.1.8`) via `backend/desktop_server.py` strictly on loopback (`127.0.0.1`
only; `CR-C1` refuses all non-loopback binds and `CR-C2` enforces
authentication on every request).

- **Thread pool:** `threaded=True`, `daemon_threads=True`,
  `request_queue_size=128`. Adequate for single-owner desktop loopback traffic
  and preserves Flask-SocketIO `threading` mode WebSockets. Waitress offers a
  bounded worker pool, which reduces thread-exhaustion risk under hostile local
  burst load, but **`waitress` is not installed or approved** (adding a
  dependency requires owner approval per `AGENTS.md` §5 and WebSocket
  qualification on Windows 11).
- **Slowloris and header limits:** `TimeoutRequestHandler` enforces a `120` s
  per-socket timeout (`CONNECTION_TIMEOUT_SECONDS = 120`), avoiding Unix-only
  `SIGALRM` hangs on Windows. Werkzeug 3.x does not expose Waitress-style
  `max_request_header_size` / `channel_timeout` queue limits; body limits rely
  on Flask/route-level constraints and request headers rely on stdlib
  `BaseHTTPRequestHandler`.
- **9-phase shutdown and debugger hardening:** `debugger_enabled()` disables
  the Werkzeug interactive debugger unconditionally in frozen builds. Shutdown
  closes the socket (`server.server_close()`) and executes
  `ApplicationRuntime.shutdown()` (`DRAINING` -> in-flight drain -> health
  monitor join -> reverse callbacks -> `supervisor.stop_all()` -> deadline
  `drain_timeout_seconds + 10 + 5 * stop_timeout` -> receipt cleanup ->
  `runtime.lock` release) following the 9 deterministic startup phases.
- **Five-service trade-off (`ADR-0010`):** Rootless Podman isolates PostgreSQL,
  Redis, Neo4j, ChromaDB, and SeaweedFS `4.40-dle.1` with read-only root
  filesystems and dropped capabilities, at the cost of one-time admin WSL2/
  Podman setup, higher RAM/disk/startup overhead, pinned-image CVE rebuilds,
  and coordinated 6-component `.dlebackup` recovery.

See `docs/ARCHITECTURE.md` (`DLE-ENG-001`) for the full comparison table.

## Multi-worker database pool sizing and persona cache (UP-6.5)

### PostgreSQL connection-pool sizing

When tuning backend workers or SQLAlchemy pool settings, enforce:

```text
workers * (pool_size + max_overflow) <= max_connections
```

Reserve additional headroom for migrations, backup/restore, health probes, and
administrative sessions (`workers * (pool_size + max_overflow) + admin_reserve <= max_connections`).

- Current defaults in `backend/config_manager.py`: `workers = 2`,
  `pool_size = 10`, `pool_recycle = 3600`, `pool_pre_ping = True` (SQLAlchemy
  default `max_overflow = 10` when unset). Note that the packaged desktop
  backend runs as a single threaded Werkzeug process (`main.py`).
- Sizing check example for a PostgreSQL server with `max_connections = 100`:
  `2 * (10 + 10) = 40 <= 100`, leaving `60` connections for background
  materialization/job runners, coordinated backup/restore, migrations, and
  supervision probes.
- Never increase `workers`, `pool_size`, or `max_overflow` without checking the
  target PostgreSQL instance's `SHOW max_connections;`.

### Optional short-TTL local persona cache

`DSQP_DYNAMIC_PERSONAS` **remains `"true"` by default**
(`backend/governed_execution/dynamic_personas.py:DYNAMIC_PERSONAS_ENV`). Cloud
runs generate query-specific axes 8-11 persona profiles via up to four
concurrent `purpose="persona"` sub-calls, falling back per component to the
deterministic scaffold on provider failure/timeout.

No automatic in-process persona cache is enabled by default so every query
receives fresh persona generation. For deployments with repeated identical
queries under latency or provider-budget constraints, an optional short-TTL
local cache keyed on `(query_hash, persona_axis, model_id, prompt_version)` is
an approved design option (never persisted across users/principals and cleared
on prompt or model changes). Operators who need zero persona sub-calls today
can explicitly set `DSQP_DYNAMIC_PERSONAS=false`.

## Operator checklist

1. Install with an administrator account through UAC, then sign in as the
   person who will use the app. That account should be a standard user.
2. Do not use "Run as administrator" on the app shortcut, and do not start it
   from an elevated shell.
3. After first launch, check the backend log for `SECURITY WARNING`. If one
   appears, close the app and start it again as a standard user.
4. Keep the user profile on an encrypted volume (BitLocker), because the audit
   log and keys live there.
5. On a shared host (Remote Desktop Services, Citrix, or a VM with other
   workloads), remember that any local process can reach a loopback port.
   Treat the API's own authentication as the boundary, not the network.
