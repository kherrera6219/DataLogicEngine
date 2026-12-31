"""Durable runners must cope with inline Future callbacks and delayed cleanup."""

from concurrent.futures import Future
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock
import uuid

import pytest

from backend.ingestion.jobs import IngestionJobRunner
from backend.knowledge_algorithms.product_workflow import KAProductRunRunner
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.simulation.jobs import SimulationJobRunner


@pytest.fixture(
    params=[
        GatewayJobRunner,
        IngestionJobRunner,
        SimulationJobRunner,
        KAProductRunRunner,
    ]
)
def runner(request, monkeypatch):
    instance = request.param(SimpleNamespace(config={}), max_workers=1)
    monkeypatch.setattr(instance._executor, "submit", Mock())
    try:
        yield instance
    finally:
        instance._executor.shutdown(cancel_futures=True)


def _bounded(action):
    errors = []

    def run():
        try:
            action()
        except BaseException as exc:
            errors.append(exc)

    thread = Thread(target=run, daemon=True)
    thread.start()
    thread.join(2)
    assert not thread.is_alive(), "Runner deadlocked on inline callback"
    assert not errors


@pytest.mark.parametrize("outcome", ["completed", "cancelled", "failed", "delayed"])
def test_inline_or_delayed_completion_releases_registration(runner, outcome, caplog):
    future = Future()
    if outcome == "completed":
        future.set_result(None)
    elif outcome == "cancelled":
        future.cancel()
    elif outcome == "failed":
        future.set_exception(ValueError("private-failure-marker"))
    runner._executor.submit.return_value = future
    job_id = str(uuid.uuid4())
    _bounded(lambda: runner.submit(job_id))
    if outcome == "delayed":
        runner.submit(job_id)
        assert runner._executor.submit.call_count == 1
        _bounded(lambda: future.set_result(None))
    if outcome == "failed":
        assert job_id in caplog.text
        assert "private-failure-marker" not in caplog.text
    assert not runner._futures


def test_old_callback_cannot_remove_replacement_or_service(runner):
    job_id = str(uuid.uuid4())
    old, new = Future(), Future()
    runner._executor.submit.side_effect = (old, new)
    entered, release = Event(), Event()
    old.add_done_callback(lambda _: (entered.set(), release.wait(3)))
    runner.submit(job_id)
    thread = Thread(target=old.set_result, args=(None,), daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
        service = object()
        if isinstance(runner, IngestionJobRunner):
            runner.submit(job_id, service=service)
        else:
            runner.submit(job_id)
    finally:
        release.set()
        thread.join(2)
    assert not thread.is_alive()
    runner.submit(job_id)
    assert runner._executor.submit.call_count == 2
    if isinstance(runner, IngestionJobRunner):
        assert runner._service_overrides[job_id] is service
    new.cancel()
    assert not runner._futures


def test_ka_product_cancel_releases_pending_callback(monkeypatch):
    runner = KAProductRunRunner(SimpleNamespace(config={}))
    future = Future()
    monkeypatch.setattr(runner._executor, "submit", Mock(return_value=future))
    run = SimpleNamespace(id=uuid.uuid4(), request_id=str(uuid.uuid4()))
    try:
        runner.submit(str(run.id))
        _bounded(lambda: runner.cancel(run))
        assert run.cancellation_requested and future.cancelled()
        assert not runner._futures
    finally:
        runner._executor.shutdown(cancel_futures=True)


def test_worker_pause_refuses_active_jobs_and_excludes_new_work(runner):
    current = Future()
    runner._executor.submit.return_value = current
    runner.submit(str(uuid.uuid4()))
    with pytest.raises(RuntimeError, match="backup_worker_jobs_active"):
        with runner.pause_for_backup(1):
            pytest.fail("An active job was not excluded")
    current.set_result(None)
    with runner.pause_for_backup(1):
        with pytest.raises(RuntimeError, match="worker_paused_for_backup"):
            runner.submit(str(uuid.uuid4()))
    runner.submit(str(uuid.uuid4()))
    assert runner._executor.submit.call_count == 2
