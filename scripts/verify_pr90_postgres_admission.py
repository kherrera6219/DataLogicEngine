"""PR90 CON-03. Race real gateway reservations on G09's private PostgreSQL.

Select this file explicitly in the PostgreSQL job. Each parameter owns a fresh
cluster. The request context supplies the authenticated identity. The dispatch
double records submissions without starting workers or contacting a provider.
"""

from concurrent.futures import ThreadPoolExecutor
from inspect import unwrap
from queue import Queue
from time import monotonic, sleep
from unittest.mock import Mock

from flask import Flask, g
import pytest
from sqlalchemy import select, text

from app import db
from backend.llm_gateway import api
from models import ExternalAPIKey, GatewayAsyncRun, GatewayVirtualModel, User

pytest_plugins = ("scripts.verify_stage3_postgres",)


def _race(engine, owner_id, submit):
    """Hold the owner until both independent backends are waiting on locks."""
    pids = Queue()
    waiting = text(
        "SELECT cardinality(pg_blocking_pids(:first)) > 0 "
        "AND cardinality(pg_blocking_pids(:second)) > 0"
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Release the lock before joining either worker, even after an error.
        with engine.connect() as control:
            control.execute(
                select(User.id).where(User.id == owner_id).with_for_update()
            ).scalar_one()
            futures = [pool.submit(submit, index, pids) for index in (0, 1)]
            first, second = pids.get(timeout=5), pids.get(timeout=5)
            assert first != second
            deadline = monotonic() + 4  # G09 configures a six-second lock timeout.
            while not control.execute(
                waiting, {"first": first, "second": second}
            ).scalar_one():
                for future in futures:
                    if future.done():
                        future.result()
                        pytest.fail("Admission completed while the owner was locked")
                if monotonic() >= deadline:
                    pytest.fail("Did not observe simultaneous PostgreSQL contention")
                sleep(0.01)
        return [future.result(timeout=20) for future in futures]


@pytest.mark.parametrize("principal", ["session", "client_key"])
@pytest.mark.parametrize("case", ["identical", "changed", "capacity"])
def test_gateway_owner_admission(ledger, monkeypatch, principal, case):
    engine = ledger.get_bind()
    assert engine.dialect.name == "postgresql"
    GatewayVirtualModel.__table__.create(bind=engine)
    GatewayAsyncRun.__table__.create(bind=engine)
    ledger.add(GatewayVirtualModel(**api.virtual_model_catalog()["dle-standard"]))
    owner = User(username="owner", _email="owner@example.invalid")
    ledger.add(owner)
    ledger.flush()
    owner_id = owner.id
    key_id = None
    if principal == "client_key":
        key = ExternalAPIKey(
            name="fixture",
            key_prefix="fixture",
            key_hash="fixture",
            user_id=owner_id,
            permissions={"scopes": ["run:create"]},
        )
        ledger.add(key)
        ledger.flush()
        key_id = key.id
    ledger.commit()
    ledger.remove()

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=engine.url,
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"connect_timeout": 5}},
        DLE_GATEWAY_JOB_QUEUE_LIMIT=1,
    )
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "pr90-disposable-fixture-secret")
    runner = Mock(spec=["submit"])
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda _: runner)
    db.init_app(app)
    create_run = unwrap(api.create_gateway_run)

    def submit(index, pids):
        payload = {
            "idempotency_key": f"pr90-key-{index if case == 'capacity' else 0}",
            "request_id": f"pr90-request-{index}",
            "virtual_model": "dle-standard",
            "messages": [
                {
                    "role": "user",
                    "content": "changed" if case == "changed" and index else "same",
                }
            ],
        }
        with app.test_request_context(
            "/api/v1/gateway/runs", method="POST", json=payload
        ):
            g.user_id = owner_id
            g.api_key = db.session.get(ExternalAPIKey, key_id) if key_id else None
            pids.put(db.session.execute(text("SELECT pg_backend_pid()")).scalar_one())
            return app.make_response(create_run())

    try:
        replies = _race(engine, owner_id, submit)
    finally:
        with app.app_context():
            db.engine.dispose()

    (winner,) = [
        r
        for r in replies
        if r.status_code == 202 and "Idempotent-Replay" not in r.headers
    ]
    other = next(r for r in replies if r is not winner)
    row = ledger.query(GatewayAsyncRun).one()
    assert row.user_id == owner_id and row.api_key_id == key_id
    assert row.status == "queued" and row.attempt_count == 0
    assert winner.get_json()["job_id"] == str(row.id)
    assert winner.get_json()["request_id"] == row.request_id
    runner.submit.assert_called_once_with(str(row.id))

    if case == "identical":
        assert other.status_code == 202
        assert other.headers["Idempotent-Replay"] == "true"
        assert other.headers["Location"] == winner.headers["Location"]
        assert other.get_json() == winner.get_json()
    elif case == "changed":
        assert other.status_code == 409
        assert other.get_json()["code"] == "IDEMPOTENCY_CONFLICT"
        assert other.get_json()["job_id"] == str(row.id)
    else:
        assert other.status_code == 429
        assert other.get_json()["code"] == "CLIENT_JOB_QUEUE_FULL"
        assert other.headers["Retry-After"] == "5"
