"""Stage 3.1 in-process transport parity, cancellation and disconnects.

Run real authenticated Flask routes and SDK serializers, job encryption and
execution, orchestration, trace persistence and SQL metering. Control retrieval,
provider dispatch, governance inputs and reasoning fixtures, with no live keys.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from inspect import unwrap
import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.governed_execution.contracts import EvidenceRecord
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.jobs import GatewayJobRunner
from extensions import db
from models import LLMProviderUsage, TraceRun, TraceStage
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator

_QUERY = "Assess the evidence"
_ANSWER = "alpha evidence [S1]"
_PROVIDER = ("openai", "gpt-6.3-astra")
_ERRORS = {
    "policy": (403, "PROVIDER_FAILURE"),
    "cancel": (409, "REQUEST_CANCELLED"),
    "timeout": (504, "PROVIDER_TIMEOUT"),
}
_TRANSPORTS = (
    "desktop",
    "desktop-stream",
    "native",
    "native-stream",
    "compatible",
    "compatible-stream",
    "job",
    "sdk",
    "sdk-async",
)


class _Probe(_Gateway):
    _record_usage = LLMGateway._record_usage

    def __init__(self, outcome, request_id, app, headers):
        super().__init__()
        self.db = db.session
        self.outcome = outcome
        self.request_id = request_id
        self.app = app
        self.headers = headers
        self.starts = []
        self.lookups = []
        self.started = asyncio.Event()
        self.cancelled = False
        self.cancel_response = None

    async def _get_eligible_providers(self, preferred=None, *args, **kwargs):
        self.lookups.append(preferred)
        providers = await super()._get_eligible_providers()
        if preferred == "google":
            providers[0].provider_type = "google"
            providers[0].model_id = "gemini-4-carbon"
            providers[0].id = "provider-2"
        return providers

    def _provider_max_retries(self, provider):
        return 2 if self.outcome == "retry" else 1

    async def _create_trace_run(self, payload, *args):
        self.persisted.append(payload)
        return await self.adapter._create_trace_run(payload, *args)

    def _cancel(self):
        self.cancel_response = self.app.test_client().post(
            f"/api/v1/gateway/requests/{self.request_id}/cancel", headers=self.headers
        )

    async def _direct_llm_call(self, provider, model, messages, *args, **kwargs):
        self.starts.append((provider.provider_type, model))
        self.started.set()
        if self.outcome == "policy":
            return {"ok": False, "error": "blocked by security policy"}
        if self.outcome == "timeout":
            raise TimeoutError("request timeout")
        if self.outcome == "retry" and len(self.starts) == 1:
            raise ConnectionError("network down")
        if self.outcome in {"cancel", "disconnect"}:
            # Run the authenticated cancellation request in a distinct Flask
            # context while the governed task is awaiting the fake provider.
            with ThreadPoolExecutor(max_workers=1) as executor:
                if self.outcome == "cancel":
                    executor.submit(self._cancel)
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
        return {
            "ok": True,
            "answer": _ANSWER,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }


@pytest.fixture
def parity(app, authenticated_client, monkeypatch, tmp_path):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(tmp_path / "memory.json"))
    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(tmp_path / "queue.db"))
    for window in ("SESSION", "DAY", "MONTH"):
        monkeypatch.setenv(f"AI_PROVIDER_CALLS_PER_{window}", "100")
        monkeypatch.setenv(f"AI_PROVIDER_TOKENS_PER_{window}", "1000000")
    # Other gateway tests reload the API with mock dependencies. The module
    # on the package can differ from the one Flask registered for this app.
    chat = unwrap(app.view_functions["gateway.gateway_chat"])
    monkeypatch.setitem(chat.__globals__, "get_offline_queue_enabled", lambda: False)
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-1", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    issued = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={
            "name": "parity",
            "scopes": ["chat", "stream", "run:create", "run:read", "run:cancel"],
        },
    )
    assert issued.status_code == 201
    key = issued.get_json()["api_key"]

    def prepare(outcome, transport):
        headers = {"Authorization": f"Bearer {key}"}
        probe = _Probe(outcome, f"stage3-{outcome}-{transport}", app, headers)

        def build(gateway, event_sink=None):
            probe.adapter = gateway
            engine = _orchestrator(probe)
            engine.event_sink = event_sink
            return engine

        monkeypatch.setattr(
            "backend.governed_execution.orchestrator.GovernedExecutionOrchestrator",
            build,
        )
        payload = {
            "virtual_model": "dle-enhanced" if outcome == "retry" else "dle-standard",
            "messages": [{"role": "user", "content": _QUERY}],
            "request_id": probe.request_id,
        }
        if outcome == "policy" and transport.startswith("desktop"):
            payload["meta"] = {"desktop_fallback_enabled": True}
        return probe, payload

    return prepare


def _sdk(probe, monkeypatch, payload, transport):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "sdk" / "UKG_Python_SDK")
    )
    from ukg_sdk import api_client
    from ukg_sdk.exceptions import UKGHTTPError

    sent = []

    def handle(req):
        sent.append((req.method, req.url.path))
        res = probe.app.test_client().open(
            req.url.path,
            method=req.method,
            json=json.loads(req.content),
            headers={"Authorization": req.headers["Authorization"]},
        )
        return httpx.Response(res.status_code, json=res.get_json())

    async def send(req):
        return await asyncio.get_running_loop().run_in_executor(None, handle, req)

    key = probe.headers["Authorization"].removeprefix("Bearer ")

    async def async_chat():
        async with api_client.UKGAsyncClient(api_key=key) as sdk:
            return await sdk.gateway.chat(**payload)

    monkeypatch.setattr(
        api_client,
        "sync_client",
        lambda *a, **kw: httpx.Client(transport=httpx.MockTransport(handle)),
    )
    monkeypatch.setattr(
        api_client,
        "async_client",
        lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(send)),
    )
    try:
        if transport == "sdk-async":
            result = asyncio.run(async_chat())
        else:
            with api_client.UKGClient(api_key=key) as sdk:
                result = sdk.gateway.chat(**payload)
    except UKGHTTPError as error:
        assert error.code == _ERRORS[probe.outcome][1]
        return error.status_code, error.detail
    finally:
        assert sent == [("POST", "/api/v1/gateway/chat")]
    return 200, result.model_dump()


def _job(probe, monkeypatch, payload):
    client = probe.app.test_client()
    runner = GatewayJobRunner(probe.app, max_workers=1)
    create_run = unwrap(probe.app.view_functions["gateway.create_gateway_run"])
    monkeypatch.setitem(
        create_run.__globals__, "get_gateway_job_runner", lambda _: runner
    )
    # Hold scheduling until a duplicate has been submitted. Then run the
    # normal worker, including durable payload decryption and result storage.
    queued = []
    monkeypatch.setattr(runner, "submit", queued.append)
    payload["idempotency_key"] = probe.request_id
    path = "/api/v1/gateway/runs"
    try:
        created = client.post(path, json=payload, headers=probe.headers)
        assert created.status_code == 202
        job_id = created.get_json()["job_id"]
        duplicate = client.post(path, json=payload, headers=probe.headers)
        assert duplicate.status_code == 202
        assert duplicate.headers["Idempotent-Replay"] == "true"
        assert duplicate.get_json()["job_id"] == job_id
        assert queued == [job_id] and not probe.starts
        runner._run(job_id)
        with probe.app.app_context():
            res = client.get(f"{path}/{job_id}/result", headers=probe.headers)
        return res.status_code, res.get_json()
    finally:
        runner.stop()


def _post(probe, desktop, transport, payload, *, buffered=True):
    headers = probe.headers
    client = probe.app.test_client()
    stream = transport.endswith("stream")
    path = "/api/v1/gateway/chat"
    if transport.startswith("compatible"):
        path = "/v1/chat/completions"
        headers = {**headers, "X-Request-ID": payload.pop("request_id")}
        payload["model"] = payload.pop("virtual_model")
        payload["stream"] = stream
    elif stream:
        path += "/stream"
    if transport.startswith("desktop"):
        client = desktop
        headers = {}
    return client.post(path, json=payload, headers=headers, buffered=buffered)


def _send(probe, desktop, monkeypatch, transport, payload):
    if transport.startswith("sdk"):
        return _sdk(probe, monkeypatch, payload, transport)
    if transport == "job":
        return _job(probe, monkeypatch, payload)
    with _post(probe, desktop, transport, payload) as res:
        if res.is_json:
            return res.status_code, res.get_json()
        assert res.mimetype == "text/event-stream"
        lines = [
            line[6:]
            for line in res.get_data(as_text=True).splitlines()
            if line.startswith("data: ")
        ]
        return res.status_code, [
            json.loads(line) if line != "[DONE]" else line for line in lines
        ]


def _stored(probe):
    assert len(probe.persisted) == 1
    run_id = UUID(str(probe.persisted[0]["trace_id"]))
    with probe.app.app_context():
        run = TraceRun.query.filter_by(run_id=run_id).one()
        stages = (
            TraceStage.query.filter_by(run_id=run_id)
            .order_by(TraceStage.step_index)
            .all()
        )
        usage = (
            LLMProviderUsage.query.filter_by(run_id=run_id)
            .order_by(LLMProviderUsage.attempt_number)
            .all()
        )
        assert run.input_message == _QUERY and run.completed_at
        assert (
            len(usage)
            == len(probe.starts)
            == len({row.idempotency_key for row in usage})
        )
        assert all(row.success == (row.status == "completed") for row in usage)
        for row in usage:
            if row.success:
                assert (row.tokens_in, row.tokens_out) == (10, 5)
        assert not CANCELLATION_REGISTRY.cancel(probe.request_id)
        assert not CANCELLATION_REGISTRY.cancel(str(run_id))
        return str(run_id), {
            "status": run.status,
            "answer": run.final_answer,
            "stages": [(row.name, row.status) for row in stages],
            "accounting": [(row.status, row.retry_index) for row in usage],
        }


def _record(case, transport, status, probe, stored):
    # The evidence generator consumes these measurements from pytest -s.
    # Never emit answers, API keys, request IDs or other principal metadata.
    facts = {field: stored[field] for field in ("status", "stages", "accounting")}
    facts.update(
        case=case, transport=transport, http=status, dispatches=len(probe.starts)
    )
    print("STAGE3_CLIENT", json.dumps(facts))


def _assert_stream(transport, body, run_id, success):
    if transport == "compatible-stream":
        assert body[-1] == "[DONE]"
        events = body[:-1]
        choices = [choice for event in events for choice in event.get("choices", [])]
        assert choices[0]["delta"] == {"role": "assistant"}
        content = "".join(choice["delta"].get("content", "") for choice in choices)
        if success:
            assert content == _ANSWER
            assert choices[-1]["finish_reason"] == "stop"
            assert events[-1]["dle"]["run_id"] == run_id
            assert all("error" not in event for event in events)
        else:
            assert not content and all(
                choice["finish_reason"] is None for choice in choices
            )
            assert events[-1]["error"]["code"] == "GATEWAY_STREAM_FAILED"
        return
    assert {event["run_id"] for event in body} == {run_id}
    kinds = [event["type"] for event in body]
    assert kinds[0] == "stage"
    if success:
        assert kinds[-4:] == ["evidence", "validation", "chunk", "done"]
        assert body[-2]["content"] == _ANSWER and "error" not in kinds
    else:
        assert set(kinds) == {"stage", "error"}
        assert body[-1]["code"] == "GATEWAY_STREAM_FAILED"


def _assert_response(probe, transport, status, body, run_id, stored):
    expected_status, code = _ERRORS.get(probe.outcome, (200, None))
    if transport.endswith("stream"):
        assert status == 200
        _assert_stream(transport, body, run_id, code is None)
        return
    assert status == expected_status
    if transport == "compatible":
        if code:
            assert body["request_id"] == probe.request_id
            assert body["error"]["code"] == code and "choices" not in body
        else:
            assert body["dle"]["run_id"] == run_id
            assert body["choices"][0]["message"]["content"] == _ANSWER
        return
    if transport in {"desktop", "native"} and not code:
        assert body["success"] is True
        body = body["data"]
    assert body["request_id"] == probe.request_id
    assert body["run_id"] == run_id and body["status"] == stored["status"]
    if code:
        assert body["code"] == code and not body.get("response")
    else:
        assert body["response"] == _ANSWER and body["citations"]
    if transport == "job":
        expected = (
            "failed" if stored["status"] == "provider_failure" else stored["status"]
        )
        assert body["job"]["status"] == expected


@pytest.mark.parametrize("outcome", ("ok", "policy", "cancel", "timeout", "retry"))
def test_stage3_client_parity(parity, authenticated_client, monkeypatch, outcome):
    reference = None
    runs = set()
    success = outcome in {"ok", "retry"}
    for transport in _TRANSPORTS:
        probe, payload = parity(outcome, transport)
        status, body = _send(
            probe, authenticated_client, monkeypatch, transport, payload
        )
        assert probe.starts == [_PROVIDER] * (2 if outcome == "retry" else 1), transport
        if outcome == "policy" and transport.startswith("desktop"):
            assert probe.lookups == [
                None,
                "google",
            ]  # Alternate offered, never dispatched.
        if outcome == "cancel":
            assert probe.cancelled and probe.cancel_response.status_code == 202
            assert probe.cancel_response.get_json()["data"]["cancelled"] is True
        run_id, stored = _stored(probe)
        assert run_id not in runs
        runs.add(run_id)
        assert stored["answer"] == (_ANSWER if success else "")
        result = (
            "completed"
            if success
            else ("cancelled" if outcome == "cancel" else "failed")
        )
        assert stored["status"] == (
            "provider_failure" if result == "failed" else result
        )
        assert stored["accounting"] == (
            [("failed", 0), ("completed", 1)] if outcome == "retry" else [(result, 0)]
        )
        stages = stored["stages"]
        assert stages[0] == ("admission", "completed")
        assert ("provider_execution", result) in stages
        assert stages[-1] == ("persistence", "completed")
        assert len(stages) == (14 if success else 9)
        if success:
            assert all(state == "completed" for _, state in stages)
        assert (("layer_10_release_gate", "completed") in stages) is success
        if reference is None:
            reference = stored
        assert stored == reference, transport
        _assert_response(probe, transport, status, body, run_id, stored)
        _record(outcome, transport, status, probe, stored)


@pytest.mark.parametrize("transport", ("native-stream", "compatible-stream"))
def test_stage3_client_disconnect(parity, authenticated_client, monkeypatch, transport):
    """Close at a real yield boundary while nested async iterators are open."""
    native = transport == "native-stream"
    probe, payload = parity("disconnect" if native else "ok", transport)
    process_stream = LLMGateway.process_stream
    finalized = []

    async def observed(*args, **kwargs):
        try:
            async for event in process_stream(*args, **kwargs):
                # Hold the first stage until the provider is in flight. The
                # compatible route emits content only after a release decision.
                if native:
                    await asyncio.wait_for(probe.started.wait(), timeout=3)
                yield event
        finally:
            finalized.append(True)

    monkeypatch.setattr(LLMGateway, "process_stream", observed)
    with _post(probe, authenticated_client, transport, payload, buffered=False) as res:
        assert res.status_code == 200
        events = iter(res.response)
        first = json.loads(next(events).decode().removeprefix("data: "))
        if native:
            assert first["type"] == "stage" and probe.started.is_set()
        else:
            assert first["choices"][0]["delta"] == {"role": "assistant"}
            second = json.loads(next(events).decode().removeprefix("data: "))
            assert second["choices"][0]["delta"]["content"] == _ANSWER
        assert not finalized
    assert finalized == [True]
    assert probe.cancelled is native
    assert probe.starts == [_PROVIDER]
    run_id, stored = _stored(probe)
    assert run_id == (first["run_id"] if native else second["dle"]["run_id"])
    assert stored["status"] == ("cancelled" if native else "completed")
    assert stored["answer"] == ("" if native else _ANSWER)
    assert stored["accounting"] == [(stored["status"], 0)]
    assert stored["stages"][-1] == ("persistence", "completed")
    _record("disconnect", transport, res.status_code, probe, stored)


@pytest.mark.parametrize("transport", ("sdk", "sdk-async"))
def test_pr90_queued_chat_receipt(parity, authenticated_client, monkeypatch, transport):
    """API-02: one SDK call must expose the queue entry from the real HTTP 202."""
    from uuid import uuid4

    from jsonschema import Draft4Validator
    import yaml

    from backend.desktop import offline_queue

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "sdk" / "UKG_Python_SDK"))
    from ukg_sdk import GatewayQueuedReceipt, api_client

    probe, payload = parity("timeout", transport)
    chat = unwrap(probe.app.view_functions["gateway.gateway_chat"])
    monkeypatch.setitem(chat.__globals__, "get_offline_queue_enabled", lambda: True)
    # Keep the encrypted test queue independent of the Windows user profile.
    monkeypatch.setattr(offline_queue, "is_available", lambda: False)
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    key = probe.headers["Authorization"].removeprefix("Bearer ")
    replies = []

    def handle(req):
        assert (req.method, req.url.path) == ("POST", "/api/v1/gateway/chat")
        client = probe.app.test_client(use_cookies=False)
        with client.post(
            req.url.path,
            data=req.content,
            content_type=req.headers["Content-Type"],
            headers={"Authorization": req.headers["Authorization"]},
        ) as response:
            assert response.status_code == 202
            assert response.mimetype == "application/json"
            replies.append(response.get_json())
            return httpx.Response(response.status_code, content=response.get_data())

    async def send(req):
        return await asyncio.to_thread(handle, req)

    async def async_chat():
        async with api_client.UKGAsyncClient(api_key=key) as sdk:
            return await sdk.gateway.chat(**payload)

    if transport == "sdk-async":
        monkeypatch.setattr(
            api_client,
            "async_client",
            lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(send)),
        )
        receipt = asyncio.run(async_chat())
    else:
        monkeypatch.setattr(
            api_client,
            "sync_client",
            lambda *a, **kw: httpx.Client(transport=httpx.MockTransport(handle)),
        )
        with api_client.UKGClient(api_key=key) as sdk:
            receipt = sdk.gateway.chat(**payload)

    (body,) = replies
    spec = yaml.safe_load((root / "docs/openapi.yaml").read_text(encoding="utf-8"))
    accepted = spec["paths"]["/gateway/chat"]["post"]["responses"]["202"]
    schema = accepted["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/GatewayQueuedReceipt"
    Draft4Validator({"components": spec["components"], **schema}).validate(body)
    assert isinstance(receipt, GatewayQueuedReceipt)
    assert receipt.queued is True and receipt.request_id == probe.request_id
    assert "response" not in body and not hasattr(receipt, "response")
    assert probe.starts == [_PROVIDER]
    run_id, stored = _stored(probe)
    assert receipt.run_id == run_id
    assert receipt.status == stored["status"] == "provider_failure"
    assert stored["answer"] == "" and stored["accounting"] == [("failed", 0)]

    with authenticated_client.get("/api/v1/gateway/offline-queue") as response:
        assert response.status_code == 200
        (saved,) = response.get_json()["data"]["items"]
    assert saved["id"] == receipt.queue_item.id == body["queue_item"]["id"]
    assert saved["idempotency_key"] == receipt.request_id
    assert saved["status"] == receipt.queue_item.status == "pending"
    assert saved["failure_class"] == receipt.queue_item.failure_class == "timeout"
    assert saved["encrypted"] is True and saved["attempts"] == 0
    assert "payload" not in saved and "payload_ciphertext" not in saved
