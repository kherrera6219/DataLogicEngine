"""Retired OIDC SSO module (fail-closed).

Identity-provider egress is not approved for this deployment model, so SSO is
retired and disabled. Symbols remain exported solely for compatibility with
existing imports and tests.
"""

from authlib.integrations.flask_client import OAuth
from flask import current_app

from core.security.egress_guard import EgressDenied

SSO_RETIRED = True
SSO_DISABLED_MESSAGE = (
    "OIDC SSO is unavailable: identity-provider egress is not approved. "
    "Remove OIDC_CLIENT_ID to start without SSO."
)

oauth = OAuth()


def configure_sso(app):
    """Fail closed when OIDC SSO is configured; remain a no-op otherwise."""
    if not app.config.get("OIDC_CLIENT_ID"):
        return

    raise EgressDenied(SSO_DISABLED_MESSAGE)


def login_sso():
    """Retired SSO login entry point (always fails closed)."""
    if not current_app.config.get("OIDC_CLIENT_ID"):
        return SSO_DISABLED_MESSAGE, 501
    raise EgressDenied(SSO_DISABLED_MESSAGE)


def handle_sso_callback():
    """Retired SSO callback handler (always fails closed)."""
    raise EgressDenied(SSO_DISABLED_MESSAGE)
