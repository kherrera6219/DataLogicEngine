"""HTTP server for the packaged desktop backend.

The backend used to start through ``app.run()``, Flask's development entry
point. That had two problems in the installed app:

* ``FLASK_DEBUG=true`` (or ``FLASK_ENV=development``) in the environment
  turned on the Werkzeug interactive debugger, which can run code.
* Request timeouts relied on ``SIGALRM``, which Windows does not have, so a
  client that stalled mid-request could hold a worker thread indefinitely.

This module keeps the same threaded Werkzeug server, so Flask-SocketIO's
threading mode keeps working over WebSockets, but starts it explicitly:
the debugger can only be enabled from source, never from a frozen build, and
every accepted connection gets a socket timeout, which works on Windows.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from werkzeug.serving import BaseWSGIServer, WSGIRequestHandler, make_server

# Socket.IO pings every 25 s and keep-alive clients reconnect freely, so a
# connection that has not sent or accepted a byte for this long is stalled.
CONNECTION_TIMEOUT_SECONDS = 120


class TimeoutRequestHandler(WSGIRequestHandler):
    """Werkzeug handler whose connections time out instead of blocking forever.

    ``socketserver.StreamRequestHandler`` applies ``timeout`` to each accepted
    socket with ``settimeout``, so blocking reads and writes raise after this
    long. Unlike the ``SIGALRM`` approach it works on Windows and in threads.
    """

    timeout = CONNECTION_TIMEOUT_SECONDS


def debug_requested(environ: Mapping[str, str]) -> bool:
    return (
        environ.get("FLASK_ENV") == "development"
        or environ.get("FLASK_DEBUG", "false").strip().lower() in {"1", "true", "yes"}
    )


def debugger_enabled(environ: Mapping[str, str], *, frozen: bool) -> bool:
    """The interactive debugger runs code, so a frozen (installed) build never enables it."""
    return debug_requested(environ) and not frozen


def build_server(app: Any, *, host: str, port: int, debug: bool) -> BaseWSGIServer:
    """Bind the threaded server. Binding happens here, so a port conflict fails fast."""
    wsgi_app = app
    if debug:
        from werkzeug.debug import DebuggedApplication

        wsgi_app = DebuggedApplication(app, evalex=True)
    return make_server(
        host=host,
        port=port,
        app=wsgi_app,
        threaded=True,
        request_handler=TimeoutRequestHandler,
    )
