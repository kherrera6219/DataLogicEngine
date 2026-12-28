"""API-03 and ARC-02. Exercise the authenticated native HTTP boundary."""

from pathlib import Path
from unittest.mock import Mock

from jsonschema import Draft4Validator
import pytest
import yaml

from backend.llm_gateway import api
from models import GatewayAsyncRun, GatewayIdempotencyRecord, LLMProviderUsage, TraceRun

CHAT = "/gateway/chat"
STREAM = "/gateway/chat/stream"
RUNS = "/gateway/runs"
NATIVE = (CHAT, STREAM, RUNS)
MARKER = "private-fixture-never-return"
PREFIX = "/api/v1"


@pytest.fixture(scope="module")
def spec():
    path = Path(__file__).resolve().parents[2] / "docs/openapi.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture
def caller(authenticated_client, app):
    issued = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={
            "name": "http-failure-fixture",
            "scopes": ["chat", "stream", "run:create", "run:read", "routing:override"],
            "max_tokens_per_request": 128,
        },
    )
    assert issued.status_code == 201
    client = app.test_client(use_cookies=False)
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + issued.get_json()["api_key"]
    return client


@pytest.fixture
def no_work(monkeypatch):
    gateway = Mock(side_effect=AssertionError("Rejected request reached execution"))
    runner = Mock(side_effect=AssertionError("Rejected request reached job dispatch"))
    monkeypatch.setattr(api, "LLMGateway", gateway)
    monkeypatch.setattr(api, "get_gateway_job_runner", runner)
    yield
    gateway.assert_not_called()
    runner.assert_not_called()
    for model in (
        GatewayAsyncRun,
        GatewayIdempotencyRecord,
        LLMProviderUsage,
        TraceRun,
    ):
        assert model.query.count() == 0


def _payload(path):
    body = {
        "messages": [{"role": "user", "content": MARKER}],
        "virtual_model": "dle-standard",
        "request_id": "fixture-request",
        "max_tokens": 64,
    }
    if path != STREAM:
        body["idempotency_key"] = "fixture-retry"
    return body


def _error(spec, response, path, status, code, *, method="post"):
    assert response.status_code == status
    assert response.mimetype == "application/json"
    assert MARKER not in response.get_data(as_text=True)
    body = response.get_json()
    response_spec = spec["paths"][path][method]["responses"][str(status)]
    schema = response_spec["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/GatewayError"
    Draft4Validator({"components": spec["components"], **schema}).validate(body)
    assert body["code"] == code
    assert body["error"] and "response" not in body
    return body


@pytest.mark.parametrize("path", NATIVE)
@pytest.mark.parametrize(
    "patch,status,code",
    [
        ({"extra_field": MARKER}, 422, "VALIDATION_ERROR"),
        ({"max_tokens": "wrong-type"}, 422, "VALIDATION_ERROR"),
        ({"mode": "enhanced"}, 422, "INVALID_VIRTUAL_MODEL"),
        ({"provider": "not-granted"}, 403, "PROVIDER_NOT_ALLOWED"),
        ({"model": "not-granted"}, 403, "MODEL_NOT_ALLOWED"),
        ({"max_tokens": 129}, 400, "MAX_TOKENS_EXCEEDED"),
    ],
    ids=["unknown-field", "token-type", "virtual-model", "provider", "model", "cap"],
)
def test_native_rejection(spec, caller, no_work, path, patch, status, code):
    reply = caller.post(PREFIX + path, json={**_payload(path), **patch})
    body = _error(spec, reply, path, status, code)
    if code == "VALIDATION_ERROR":
        assert body["error"]["code"] == code
        assert next(iter(patch)) in body["error"]["details"]["validation_errors"]
    if code == "MAX_TOKENS_EXCEEDED":
        assert body["max_tokens_per_request"] == 128


@pytest.mark.parametrize("path", NATIVE)
def test_non_object_body_is_a_classified_validation_failure(
    spec, caller, no_work, path
):
    reply = caller.post(PREFIX + path, json=[MARKER])
    _error(spec, reply, path, 422, "VALIDATION_ERROR")


@pytest.mark.parametrize("path", [CHAT, STREAM])
def test_missing_messages_prevents_execution(spec, caller, no_work, path):
    reply = caller.post(PREFIX + path, json={"request_id": "fixture-request"})
    _error(spec, reply, path, 400, "MESSAGES_REQUIRED")


@pytest.mark.parametrize("path", [CHAT, STREAM])
@pytest.mark.parametrize("malformed", [b"{broken", b"", b"[1,"])
def test_unparseable_chat_body_preserves_bad_request(
    spec, caller, no_work, path, malformed
):
    reply = caller.post(PREFIX + path, data=malformed, content_type="application/json")
    body = _error(spec, reply, path, 400, "MESSAGES_REQUIRED")
    assert body["error"] == "messages required"


@pytest.mark.parametrize("path", NATIVE)
def test_json_null_is_valid_json_but_not_an_object(spec, caller, no_work, path):
    reply = caller.post(PREFIX + path, data=b"null", content_type="application/json")
    _error(spec, reply, path, 422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    "extra,status,code,param",
    [
        ({"max_tokens": 129}, 400, None, None),
        ({"extra": MARKER}, 422, "VALIDATION_ERROR", "extra"),
    ],
)
def test_compatibility_errors_remain_nested(
    caller, no_work, extra, status, code, param
):
    reply = caller.post(
        "/v1/chat/completions",
        json={"model": "dle-standard", "messages": _payload(CHAT)["messages"], **extra},
    )
    assert reply.status_code == status
    assert MARKER not in reply.get_data(as_text=True)
    body = reply.get_json()
    assert set(body) == {"error"}
    error = body["error"]
    assert error["type"] == "invalid_request_error" and error["message"]
    assert error["param"] == param and error["code"] == code


@pytest.mark.parametrize("path", NATIVE)
@pytest.mark.parametrize(
    "cause,status,code",
    [
        ("invalid-client", 401, "INVALID_CLIENT_KEY"),
        ("oversize", 413, "REQUEST_BODY_TOO_LARGE"),
        ("limited", 429, "CLIENT_RATE_LIMITED"),
        ("unavailable", 503, "GATEWAY_LIMITER_UNAVAILABLE"),
    ],
)
def test_client_admission(
    spec, app, caller, no_work, monkeypatch, path, cause, status, code
):
    from backend.llm_gateway.admission_limiter import (
        AdmissionDecision,
        GatewayLimiterUnavailable,
    )

    payload = _payload(path)
    if cause == "invalid-client":
        caller.environ_base["HTTP_AUTHORIZATION"] = "Bearer ukg_" + MARKER
    elif cause == "oversize":
        monkeypatch.setitem(app.config, "DLE_GATEWAY_MAX_REQUEST_BYTES", 16384)
        payload["messages"][0]["content"] = MARKER * 1000
    else:
        monkeypatch.setitem(app.config, "DLE_USE_REDIS", True)
        limiter = Mock()
        monkeypatch.setattr(api.AtomicGatewayLimiter, "from_url", lambda url: limiter)
        if cause == "limited":
            limiter.admit.return_value = AdmissionDecision(
                allowed=False, count=60, limit=60, remaining=0, retry_after_seconds=17
            )
        else:
            limiter.admit.side_effect = GatewayLimiterUnavailable(MARKER)
    reply = caller.post(PREFIX + path, json=payload)
    body = _error(spec, reply, path, status, code)
    if cause == "limited":
        assert body["limit"] == 60 and body["remaining"] == 0
        assert body["retry_after_seconds"] == int(reply.headers["Retry-After"]) == 17


def test_authenticated_run_admission_keeps_the_original_job(
    spec, app, caller, monkeypatch
):
    monkeypatch.setitem(app.config, "DLE_GATEWAY_JOB_QUEUE_LIMIT", 1)
    runner = Mock()
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda app: runner)
    payload = _payload(RUNS)
    url = PREFIX + RUNS
    created = caller.post(url, json=payload)
    assert created.status_code == 202
    job = created.get_json()["job_id"]
    assert created.headers["Location"] == f"{url}/{job}"
    assert int(created.headers["Retry-After"]) > 0
    conflict = caller.post(url, json={**payload, "max_tokens": 32})
    body = _error(spec, conflict, RUNS, 409, "IDEMPOTENCY_CONFLICT")
    assert body["request_id"] == payload["request_id"] and body["job_id"] == job
    full = caller.post(url, json={**payload, "idempotency_key": "other-retry"})
    _error(spec, full, RUNS, 429, "CLIENT_JOB_QUEUE_FULL")
    assert int(full.headers["Retry-After"]) > 0
    invalid = caller.get(url, query_string={"status": MARKER})
    _error(spec, invalid, RUNS, 400, "INVALID_STATUS", method="get")
    assert GatewayAsyncRun.query.one().status == "queued"
    runner.submit.assert_called_once_with(job)
    assert LLMProviderUsage.query.count() == TraceRun.query.count() == 0


@pytest.mark.parametrize(
    "restriction,status,code",
    [
        ("provider", 403, "PROVIDER_NOT_ALLOWED"),
        ("model", 403, "MODEL_NOT_ALLOWED"),
        ("tokens", 400, "MAX_TOKENS_EXCEEDED"),
    ],
)
def test_encrypted_job_rechecks_tightened_policy_before_provider_work(
    app, caller, spec, monkeypatch, restriction, status, code
):
    from backend.llm_gateway.jobs import GatewayJobRunner
    from extensions import db
    from models import ExternalAPIKey

    dispatch = Mock()
    gateway = Mock(side_effect=AssertionError("Denied job reached execution"))
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda app: dispatch)
    monkeypatch.setattr(api, "LLMGateway", gateway)
    key = ExternalAPIKey.query.one()
    key.allowed_providers = ["fixture-provider"]
    key.allowed_models = ["fixture-model"]
    db.session.commit()
    payload = {
        **_payload(RUNS),
        "provider": "fixture-provider",
        "model": "fixture-model",
    }
    created = caller.post(PREFIX + RUNS, json=payload)
    assert created.status_code == 202
    job_id = created.get_json()["job_id"]
    dispatch.submit.assert_called_once_with(job_id)
    queued = GatewayAsyncRun.query.one()
    assert queued.status == "queued" and queued.api_key_id == key.id
    assert queued.request_ciphertext and MARKER not in queued.request_ciphertext

    if restriction == "provider":
        key.allowed_providers = ["different-provider"]
    elif restriction == "model":
        key.allowed_models = ["different-model"]
    else:
        key.max_tokens_per_request = payload["max_tokens"] - 1
    db.session.commit()
    db.session.remove()
    worker = GatewayJobRunner(app, max_workers=1)
    try:
        worker._run(job_id)
    finally:
        worker.stop()
    db.session.remove()

    result = caller.get(created.get_json()["result_url"])
    assert result.status_code == status
    saved = GatewayAsyncRun.query.one()
    assert saved.status == "failed" and saved.attempt_count == 1
    assert saved.response_ciphertext and saved.response_encryption
    gateway.assert_not_called()
    assert LLMProviderUsage.query.count() == TraceRun.query.count() == 0
    assert result.get_json().get("code") == code
    body = _error(spec, result, RUNS + "/{job_id}/result", status, code, method="get")
    assert body["request_id"] == payload["request_id"]
    assert body["job"]["job_id"] == job_id
    assert body["job"]["error_code"] == saved.error_code == code
