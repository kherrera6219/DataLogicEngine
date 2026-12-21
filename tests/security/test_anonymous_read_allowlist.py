"""CR-C2: no read route answers an anonymous caller except a fixed allowlist.

Loopback is not a trust boundary: any local process can reach the listener.
``test_phase1_anonymous_mutations`` proves every mutation route refuses an
anonymous caller. This suite closes the read side: it requests every live GET
rule without a session and fails if any route outside the allowlist answers
with a success or redirect status. A new public route must be added here
deliberately, with its reason.
"""

from __future__ import annotations

from tests.security.test_phase1_anonymous_mutations import _sample_route_path

# endpoint -> why it may answer before sign-in
ANONYMOUS_READ_ALLOWLIST = {
    "auth_api.check_auth": "reports only whether the caller is signed in",
    "auth_api.csrf_token": "issues the CSRF token the sign-in request must carry",
    "api.api_health": "desktop shell readiness probe; component status only",
    "ka.health_check": "algorithm registry readiness probe; counts only",
    "dle_core.health": "process health probe; no data",
    "dle_core.live": "process liveness probe; no data",
    "dle_core.ready": "readiness probe; reasons are sanitized code tokens",
}

FORBIDDEN_IN_PUBLIC_BODIES = (
    "password",
    "api_key",
    "traceback",
    "c:\\",
)


def _anonymous_get_responses(app, client):
    for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
        if "GET" not in (rule.methods or ()) or rule.endpoint == "static":
            continue
        yield rule, client.get(_sample_route_path(rule.rule))


# A refusal is an explicit authentication or authorization answer. A 5xx is
# not: a route that crashes for an anonymous caller has no guard, and it starts
# answering the moment its bug is fixed. Counting it as refused let ten broken,
# unguarded routes pass this gate.
REFUSAL_STATUSES = frozenset({401, 403})


def test_only_allowlisted_reads_answer_anonymous_callers(app, client):
    unexpected = [
        f"{rule.rule} ({rule.endpoint}) -> {response.status_code}"
        for rule, response in _anonymous_get_responses(app, client)
        if response.status_code not in REFUSAL_STATUSES
        and rule.endpoint not in ANONYMOUS_READ_ALLOWLIST
    ]
    assert unexpected == [], (
        "anonymous read routes outside the allowlist:\n" + "\n".join(unexpected)
    )


def test_allowlist_names_only_live_endpoints(app):
    live = {rule.endpoint for rule in app.url_map.iter_rules()}
    assert set(ANONYMOUS_READ_ALLOWLIST) <= live


def test_public_reads_disclose_no_secrets_or_internals(app, client):
    leaks = []
    for rule, response in _anonymous_get_responses(app, client):
        if rule.endpoint not in ANONYMOUS_READ_ALLOWLIST:
            continue
        raw = response.get_data(as_text=True)
        secret_key = str(app.config.get("SECRET_KEY") or "")
        if secret_key and secret_key in raw:
            leaks.append(f"{rule.rule}: SECRET_KEY value")
        body = raw.lower()
        leaks.extend(
            f"{rule.rule}: {term}"
            for term in FORBIDDEN_IN_PUBLIC_BODIES
            if term in body
        )
    assert leaks == []
