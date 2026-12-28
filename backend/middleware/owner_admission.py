"""Bound expensive operations for the one local owner, independently of IP."""

from threading import BoundedSemaphore, Lock

from flask import current_app, jsonify, request

# Each app owns a finite set of pools. GETs used for navigation and polling
# never borrow execution slots. Aliases resolve to the same view function.
GROUPS = {
    "model": (
        2,
        {
            "gateway_chat",
            "gateway_chat_stream",
            "openai_compatible_chat_completions",
            "execute_product_run",
            "execute_algorithm",
            "execute_high_stakes_workflow",
            "batch_execute",
        },
    ),
    "media": (
        1,
        {"process_document", "analyze_video", "transcribe_audio", "synthesize_speech"},
    ),
    "connector": (2, {"call_tool"}),
    "export": (
        1,
        {
            "export_dataset_endpoint",
            "export_audit_logs_route",
            "export_compliance_report",
            "export_user_data",
            "export_memory",
            "export_run",
            "export_usage_ledger",
            "export_pillars",
        },
    ),
}
VIEW_GROUP = {name: group for group, (_, names) in GROUPS.items() for name in names}
_LEASE = "dle.owner_admission"


def _hold_stream(response, pool):
    """Release on the last byte, iterator error, or early WSGI close."""
    original = response.response
    length = response.content_length
    released = Lock()

    def release_once():
        if released.acquire(blocking=False):
            pool.release()

    def deliver():
        written = 0
        try:
            for part in original:
                written += len(part.encode("utf-8") if isinstance(part, str) else part)
                if length is not None and written >= length:
                    release_once()
                yield part
        finally:
            release_once()

    response.direct_passthrough = False
    response.response = deliver()
    response.call_on_close(release_once)
    if hasattr(original, "close"):
        response.call_on_close(original.close)


def install_owner_admission(app, is_owner):
    pools = {key: BoundedSemaphore(limit) for key, (limit, _) in GROUPS.items()}

    @app.before_request
    def bound_owner_operations():
        if request.method in {"OPTIONS", "HEAD"}:
            return None
        view = current_app.view_functions.get(request.endpoint)
        group = VIEW_GROUP.get(getattr(view, "__name__", ""))
        if group is None:
            return None
        if getattr(view, "__dle_auth_guard__", "") == "gateway-api-key-or-session":
            from backend.llm_gateway.api import _presented_client_key

            # The gateway verifies these credentials and applies per-key limits.
            # Avoid resolving a second, unrelated session identity here.
            if (_presented_client_key() or "").startswith("ukg_"):
                return None
        if not is_owner():
            return None
        pool = pools[group]
        if not pool.acquire(blocking=False):
            response = jsonify(
                {
                    "code": "OWNER_BUSY",
                    "error": "Another operation is using this resource. Retry shortly.",
                }
            )
            response.status_code = 429
            response.headers["Retry-After"] = "2"
            response.headers["Cache-Control"] = "no-store"
            return response
        request.environ[_LEASE] = pool
        return None

    @app.after_request
    def transfer_stream_lease(response):
        if response.is_streamed:
            pool = request.environ.pop(_LEASE, None)
            if pool is not None:
                # send_file normally bypasses Response.close. Keep the iterable
                # streaming through Werkzeug so a disconnect also frees its slot.
                _hold_stream(response, pool)
        return response

    @app.teardown_request
    def release_owner_slot(_error):
        pool = request.environ.pop(_LEASE, None)
        if pool is not None:
            pool.release()
