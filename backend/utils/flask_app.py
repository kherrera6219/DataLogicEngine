"""Typed access to the application object behind ``flask.current_app``."""

from __future__ import annotations

from typing import cast

from flask import Flask, current_app
from werkzeug.local import LocalProxy


def current_flask_app() -> Flask:
    """Return the real application object behind ``flask.current_app``.

    Equivalent to ``current_app._get_current_object()``: raises
    ``RuntimeError`` outside an application context. Flask types
    ``current_app`` as ``Flask``, which hides the proxy method from mypy.
    """
    return cast("LocalProxy[Flask]", current_app)._get_current_object()
