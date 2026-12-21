def test_service_routes_are_registered_in_main_app(app):
    """Guard against unwired blueprints in the primary Flask app path."""
    rules = {str(rule.rule) for rule in app.url_map.iter_rules()}

    expected_rules = {
        "/api/methods",
        "/api/methods/cross-sector",
        "/api/contextual/experts",
        "/api/honeycomb/generate",
        "/api/search/global",
    }

    missing = sorted(route for route in expected_rules if route not in rules)
    assert not missing, f"Expected wired service routes were missing: {missing}"


def test_removed_server_rendered_page_routes_are_not_registered(app):
    """Chat and knowledge graph UI are owned by Electron/Next, not Flask templates."""
    rules = {str(rule.rule) for rule in app.url_map.iter_rules()}

    assert "/chat" not in rules
    assert "/knowledge-graph" not in rules
    # Template pages whose templates no longer exist (they only answered 500).
    for removed in ("/api-docs", "/about", "/contact", "/terms", "/privacy"):
        assert removed not in rules


def test_unimplemented_context_expert_routes_refuse_anonymous_callers(client):
    """Context experts have no backing store: anonymous callers get 401."""
    response = client.get("/api/contextual/experts")

    assert response.status_code == 401
    assert response.get_json()["code"] == "UNAUTHORIZED"


def test_unimplemented_context_expert_routes_answer_501_when_signed_in(
    client, monkeypatch
):
    """A signed-in caller learns the capability is missing instead of seeing 500."""
    from backend.auth import api_decorators

    monkeypatch.setattr(api_decorators, "check_api_auth", lambda: (True, object()))
    for path in (
        "/api/contextual/experts",
        "/api/contextual/experts/e1",
        "/api/contextual/expertise-model/e1",
        "/api/contextual/by-sector/s1",
        "/api/contextual/branch-structure",
    ):
        response = client.get(path)
        assert response.status_code == 501, path
        assert response.get_json()["code"] == "CONTEXT_EXPERTS_NOT_IMPLEMENTED"
