# ruff: noqa: E402
import gc
import os
import sys
import tempfile
import warnings
import atexit
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables for tests
load_dotenv()

# Force in-memory storage for tests to avoid Redis dependencies
os.environ["IS_DESKTOP_APP"] = "false"
os.environ["RATELIMIT_STORAGE_URI"] = "memory://"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"  # Keep URL but we'll disable it
os.environ["USE_REDIS"] = "False"
os.environ["SESSION_TYPE"] = "null"  # Disable flask-session for tests if possible
# DSQP persona construction must not reach a live local model during tests:
# the suite validates the deterministic scaffold, and the LLM-assisted path is
# covered separately with an injected stub client. (A machine with Ollama
# listening but a slow/unloadable model would otherwise add a 20s timeout per
# persona axis.) Tests that exercise the LLM path set this flag themselves.
os.environ["DSQP_LLM_ASSISTED"] = "false"
# Same reasoning for the governed path's cloud persona sub-calls: fake gateways
# count every provider call, so persona generation is exercised by its own
# tests (tests/governed_execution/test_dynamic_personas.py), which turn it on.
os.environ["DSQP_DYNAMIC_PERSONAS"] = "false"
os.environ.setdefault(
    "ENCRYPTION_KEK_SECRET", "pytest-only-encryption-kek-secret-32-bytes"
)
os.environ.setdefault(
    "UKG_KEY_DIR",
    str(Path(__file__).resolve().parent.parent / ".pytest_cache" / "security_keys"),
)

# Ensure repository root is on the Python path for tests
ROOT_DIR = Path(__file__).resolve().parent.parent
_TEST_RUNTIME = tempfile.TemporaryDirectory(prefix="dle-tests-")
_TEST_RUNTIME_CLEANED = False
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Lazy imports of ``app.app`` must never bind a test process to the real local
# installation identity.  Keep the default application proxy in the same
# process-scoped disposable root as explicit test app factories.
os.environ["DLE_RUNTIME_ROOT"] = str(Path(_TEST_RUNTIME.name) / "default")

import pytest
from flask import has_app_context
from app import create_app, db
from extensions import limiter, login_manager
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from backend.runtime import ApplicationRuntime

# Shared helpers live in a regular importable module (not this conftest) so test
# modules can import them by a collision-free name. Re-exported here for
# backward compatibility with any `from conftest import ...` call sites. See A18.
from tests._helpers import (
    TEST_DATABASE_URL,
    authenticate_client_session,
    drop_all_test_tables,
    is_sqlite_test_db,  # noqa: F401  (re-exported for tests)
)

# Pytest loads this file as ``conftest`` while existing tests also import its
# public helpers as ``tests.conftest``. Bind both names to the same module so
# those imports do not create a second application/runtime and cleanup handler.
if __name__ == "conftest":
    sys.modules.setdefault("tests.conftest", sys.modules[__name__])


flask_app = create_app(
    "testing",
    {
        "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL,
        "DLE_RUNTIME_ROOT": str(Path(_TEST_RUNTIME.name) / "app"),
        "DLE_INITIALIZE_SCHEMA": False,
        "DLE_INITIALIZE_STORES": False,
        "DLE_START_MANAGED_SERVICES": False,
        "DLE_START_BACKGROUND_WORKERS": False,
    },
    start_runtime=True,
)


def _cleanup_test_runtime():
    """Release every runtime owned by this fixture root before removing it."""
    global _TEST_RUNTIME_CLEANED
    if _TEST_RUNTIME_CLEANED:
        return
    owned_root = Path(_TEST_RUNTIME.name).resolve()
    for candidate in gc.get_objects():
        if isinstance(
            candidate, ApplicationRuntime
        ) and candidate.runtime_root.resolve().is_relative_to(owned_root):
            candidate.shutdown()
    _TEST_RUNTIME.cleanup()
    _TEST_RUNTIME_CLEANED = True


atexit.register(_cleanup_test_runtime)


def _dispose_sqlalchemy_engines() -> None:
    """Dispose SQLAlchemy engines to reduce leaked sqlite handles in tests."""
    for engine in list(db.engines.values()):
        engine.dispose()


def _dispose_stray_sqlalchemy_engines() -> None:
    """Dispose any Engine instances not tracked by flask-sqlalchemy bind maps."""
    for obj in gc.get_objects():
        if isinstance(obj, Engine):
            try:
                obj.dispose()
            except (SQLAlchemyError, OSError, ReferenceError) as exc:
                warnings.warn(
                    f"Failed to dispose stray SQLAlchemy engine {obj!r}: {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )


def _stop_test_background_workers() -> None:
    """Drain fixture-owned workers before rebinding or deleting SQLite."""
    for extension_name in (
        "dle_gateway_job_runner",
        "dle_ingestion_job_runner",
        "dle_simulation_job_runner",
        "dle_ka_product_runner",
    ):
        runner = flask_app.extensions.pop(extension_name, None)
        if runner is not None:
            runner.stop()


@pytest.fixture
def app(tmp_path_factory):
    """Provide app fixture for tests that need app context."""
    flask_app.config["TESTING"] = True
    flask_app.config["SQLALCHEMY_DATABASE_URI"] = TEST_DATABASE_URL
    flask_app.config["WTF_CSRF_ENABLED"] = False
    flask_app.config["CACHE_TYPE"] = "NullCache"
    flask_app.config["RATELIMIT_ENABLED"] = False
    flask_app.config["CORS_ORIGINS"] = "*"
    flask_app.config["CORS_RESOURCES"] = {r"/*": {"origins": "*"}}

    # Remove Limiter from before_request_funcs to avoid Redis connection
    for key in list(flask_app.before_request_funcs.keys()):
        flask_app.before_request_funcs[key] = [
            f
            for f in flask_app.before_request_funcs[key]
            if "check_request_limit" not in getattr(f, "__name__", "")
        ]

    from limits.storage.memory import MemoryStorage

    limiter._storage = MemoryStorage()
    limiter.enabled = False

    from models import User

    # Rebind user loader on each test app setup because the suite imports
    # multiple app factories that can overwrite global LoginManager callbacks.
    @login_manager.user_loader
    def _load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    with flask_app.app_context(), pytest.MonkeyPatch.context() as monkeypatch:
        _stop_test_background_workers()
        db.session.remove()
        _dispose_sqlalchemy_engines()
        if is_sqlite_test_db():
            # The shared app was initialized before fixture selection. Rebind its
            # actual engine, not just the URI, to an independently owned file.
            db_path = tmp_path_factory.mktemp("dle-database") / "fixture.sqlite3"
            url = f"sqlite:///{db_path.as_posix()}"
            monkeypatch.setitem(flask_app.config, "SQLALCHEMY_DATABASE_URI", url)
            engine = create_engine(url, connect_args={"check_same_thread": False})
            monkeypatch.setitem(db.engines, None, engine)
        root = flask_app.extensions["dle_runtime"].runtime_root
        policy_path = root / "config" / "retention-policies.json"
        if not policy_path.resolve().is_relative_to(Path(_TEST_RUNTIME.name).resolve()):
            raise RuntimeError("Retention fixture outside disposable runtime")
        try:
            drop_all_test_tables()
            db.create_all()
            yield flask_app
        finally:
            try:
                _stop_test_background_workers()
                db.session.remove()
                drop_all_test_tables()
            finally:
                db.session.remove()
                for bound_engine in db.engines.values():
                    bound_engine.dispose()
                policy_path.unlink(missing_ok=True)


@pytest.fixture(scope="session", autouse=True)
def _final_engine_cleanup():
    """Ensure all SQLAlchemy pools are disposed once at the end of the test session."""
    yield
    with flask_app.app_context():
        db.session.remove()
        _dispose_sqlalchemy_engines()
        _dispose_stray_sqlalchemy_engines()
    flask_app.extensions["dle_runtime"].shutdown()
    import app as app_module

    compatibility_app = app_module._default_app
    if compatibility_app is not None:
        compatibility_app.extensions["dle_runtime"].shutdown()
    _cleanup_test_runtime()


@pytest.fixture
def client(app):
    """Create test client."""
    with app.test_client() as test_client:
        yield test_client


def create_test_user(
    *,
    username="testuser",
    email="test@example.com",
    password="SecureTest789$#@",
    role="user",
    is_admin=False,
    active=True,
    sid=None,
):
    """Create or update a local test user and return its database id."""
    if not has_app_context():
        with flask_app.app_context():
            return create_test_user(
                username=username,
                email=email,
                password=password,
                role=role,
                is_admin=is_admin,
                active=active,
                sid=sid,
            )

    from models import User

    user = User.query.filter_by(username=username).first()
    if user is None:
        user = User()
        user.username = username
        db.session.add(user)

    # Test fixtures should not depend on field-encryption audit side effects.
    user._email = email
    # `role`/`is_admin` params are accepted for call-site back-compat but no longer
    # persisted — the columns were removed under single-mode (auth-deprecation Phase E).
    user.active = active
    user.sid = sid
    if password:
        from werkzeug.security import generate_password_hash

        user.password_hash = generate_password_hash(password)

    db.session.commit()
    return user.id


def seed_login_session(
    client,
    app,
    *,
    username="testuser",
    email=None,
    role="user",
    is_admin=False,
    sid=None,
):
    """Provision a local user and seed a Flask-Login session.

    Route-independent test login helper. The app is local-first / desktop-only;
    the public web ``/register`` and ``/login`` routes were intentionally
    removed in favour of the desktop auto-login flow, which ends by calling
    ``flask_login.login_user(user)``. This helper reproduces that end state
    without depending on removed routes or Windows identity resolution.
    """
    email = email or f"{username}@local.ukg"
    sid = sid or f"S-1-5-21-{username.upper()}"
    with app.app_context():
        user_id = create_test_user(
            username=username,
            email=email,
            password="SecureTest789$#@",
            role=role,
            is_admin=is_admin,
            sid=sid,
        )
    authenticate_client_session(client, user_id)
    return user_id


def login_test_client(
    client,
    *,
    username="testuser",
    email="test@example.com",
    password="SecureTest789$#@",
    role="user",
    is_admin=False,
    active=True,
):
    """Create a test user and authenticate the client without legacy web auth routes."""
    user_id = create_test_user(
        username=username,
        email=email,
        password=password,
        role=role,
        is_admin=is_admin,
        active=active,
    )
    return authenticate_client_session(client, user_id)


@pytest.fixture
def authenticated_client(app, client):
    """Create an authenticated test client.

    This app is local-first / desktop-only: the public web ``/register`` and
    ``/login`` routes were intentionally removed (see commit
    ``refactor(auth): remove dead web-app auth routes; keep desktop-only
    endpoints``). The real authentication entry point is the desktop
    auto-login flow, which resolves a Windows identity, auto-provisions a
    local ``User``, and then calls ``flask_login.login_user(user)`` to
    establish a Flask-Login session.

    Rather than depend on removed routes (or on Windows identity resolution,
    which is unavailable in CI), this fixture reproduces that end state
    directly via :func:`seed_login_session`. This is route-independent and
    matches the session a successful desktop auto-login would produce.
    """
    seed_login_session(client, app, username="testuser", email="test@example.com")
    return client
