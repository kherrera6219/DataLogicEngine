def test_service_routes_are_registered_in_main_app(app):
    """Guard against unwired v1 blueprints and confirm legacy prefixes stay off (UP-4.1)."""
    rules = {str(rule.rule) for rule in app.url_map.iter_rules()}

    expected_v1_rules = {
        "/api/v1/search/nodes",
        "/api/v1/search/global",
        "/api/v1/search/suggest",
    }
    missing = sorted(route for route in expected_v1_rules if route not in rules)
    assert not missing, f"Expected wired v1 service routes were missing: {missing}"

    legacy_rules = {
        "/api/methods",
        "/api/methods/cross-sector",
        "/api/contextual/experts",
        "/api/honeycomb/generate",
        "/api/search/global",
    }
    unexpected = sorted(route for route in legacy_rules if route in rules)
    assert not unexpected, (
        f"Legacy API prefixes must be disabled by default (UP-4.1): {unexpected}"
    )


def test_removed_server_rendered_page_routes_are_not_registered(app):
    """Chat and knowledge graph UI are owned by Electron/Next, not Flask templates."""
    rules = {str(rule.rule) for rule in app.url_map.iter_rules()}

    assert "/chat" not in rules
    assert "/knowledge-graph" not in rules
    # Template pages whose templates no longer exist (they only answered 500).
    for removed in ("/api-docs", "/about", "/contact", "/terms", "/privacy"):
        assert removed not in rules


def test_unimplemented_context_expert_routes_refuse_anonymous_callers(client):
    """Legacy context expert routes are unmounted by default (404)."""
    response = client.get("/api/contextual/experts")
    assert response.status_code == 404


def test_unimplemented_context_expert_routes_answer_501_when_signed_in(
    tmp_path, monkeypatch
):
    """When legacy prefixes are explicitly enabled, signed-in callers get 501."""
    from app import create_app
    from backend.auth import api_decorators

    monkeypatch.setenv("DLE_LEGACY_API_PREFIXES", "true")
    monkeypatch.setenv("TESTING", "true")
    monkeypatch.setenv("DLE_TESTING", "true")
    legacy_app = create_app(
        "testing",
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'legacy_ctx.db'}",
            "DLE_RUNTIME_ROOT": str(tmp_path / "runtime"),
            "DLE_INITIALIZE_SCHEMA": True,
            "DLE_INITIALIZE_STORES": False,
            "DLE_START_MANAGED_SERVICES": False,
            "DLE_START_BACKGROUND_WORKERS": False,
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "DLE_LEGACY_API_PREFIXES": True,
        },
        start_runtime=False,
    )
    legacy_client = legacy_app.test_client()
    unsigned = legacy_client.get("/api/contextual/experts")
    assert unsigned.status_code == 401
    assert unsigned.get_json()["code"] == "UNAUTHORIZED"
    monkeypatch.setattr(api_decorators, "check_api_auth", lambda: (True, object()))
    for path in (
        "/api/contextual/experts",
        "/api/contextual/experts/e1",
        "/api/contextual/expertise-model/e1",
        "/api/contextual/by-sector/s1",
        "/api/contextual/branch-structure",
    ):
        response = legacy_client.get(path)
        assert response.status_code == 501, path
        assert response.get_json()["code"] == "CONTEXT_EXPERTS_NOT_IMPLEMENTED"
