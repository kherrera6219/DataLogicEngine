"""
Request Timeout Middleware

Implements request timeout to prevent long-running requests from
exhausting server resources and to protect against slowloris attacks.
"""

from contextvars import ContextVar, Token
import logging
import os
import signal
import time
from functools import wraps
from flask import g, has_request_context, jsonify, request

logger = logging.getLogger(__name__)

_REQUEST_DEADLINE: ContextVar[float | None] = ContextVar(
    "dle_request_deadline_monotonic", default=None
)


class TimeoutError(Exception):
    """Custom exception for request timeouts."""

    pass


def current_request_deadline() -> float | None:
    """Return the active cooperative monotonic request deadline, if any."""
    return _REQUEST_DEADLINE.get()


def remaining_request_timeout() -> float | None:
    """Return remaining seconds until the active request deadline, if any."""
    deadline = _REQUEST_DEADLINE.get()
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def check_request_deadline(message: str = "Request timeout exceeded") -> None:
    """Raise TimeoutError if the active cooperative monotonic deadline elapsed."""
    deadline = _REQUEST_DEADLINE.get()
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError(message)


def timeout_handler(signum, frame):
    """Signal handler for timeout."""
    raise TimeoutError("Request timeout exceeded")


class RequestTimeout:
    """
    Middleware for implementing request timeouts.

    This prevents slow clients or long-running operations from
    tying up worker processes indefinitely.
    """

    def __init__(self, app=None, timeout=None):
        """
        Initialize timeout middleware.

        Args:
            app: Flask application
            timeout: Timeout in seconds (default: 30)
        """
        self._timeout_explicit = timeout is not None
        self.timeout = 30 if timeout is None else int(timeout)
        self.app = app
        if app is not None:
            self.init_app(app)

    def init_app(self, app):
        """Initialize the middleware with Flask app."""
        # Environment timeout applies only when caller did not pass one explicitly.
        if not self._timeout_explicit:
            self.timeout = int(os.environ.get("REQUEST_TIMEOUT", self.timeout))

        # Configure timeout for gunicorn
        app.config["REQUEST_TIMEOUT"] = self.timeout

        # Cooperative monotonic deadline works on every platform including
        # Windows without signal-based interruption or ERROR log spam.
        app.before_request(self.start_timeout)
        app.after_request(self.cancel_timeout)
        app.teardown_request(self._teardown_timeout)
        if not hasattr(signal, "SIGALRM"):
            logger.debug(
                "SIGALRM unavailable on this platform; using cooperative "
                "monotonic request deadline (%ds).",
                self.timeout,
            )

    def start_timeout(self):
        """Start the request deadline (and SIGALRM where supported)."""
        # Skip timeout for health check endpoints
        if request.endpoint and request.endpoint in ["health", "static"]:
            return

        new_deadline = time.monotonic() + max(0.0, float(self.timeout))
        existing_deadline = _REQUEST_DEADLINE.get()
        effective_deadline = (
            min(existing_deadline, new_deadline)
            if existing_deadline is not None
            else new_deadline
        )
        token: Token[float | None] = _REQUEST_DEADLINE.set(effective_deadline)
        if has_request_context():
            g._dle_timeout_token = token

        # Only set signal alarm on Unix-like systems
        if hasattr(signal, "SIGALRM"):
            try:
                signal.signal(signal.SIGALRM, timeout_handler)
                signal.alarm(self.timeout)
            except Exception as e:
                logger.error(f"Failed to set timeout: {e}")

    def _reset_deadline(self) -> None:
        if has_request_context():
            token = getattr(g, "_dle_timeout_token", None)
            if token is not None:
                _REQUEST_DEADLINE.reset(token)
                delattr(g, "_dle_timeout_token")

    def cancel_timeout(self, response):
        """Cancel the timeout deadline/timer after processing request."""
        self._reset_deadline()
        # Only cancel timeout on Unix-like systems
        if hasattr(signal, "SIGALRM"):
            try:
                signal.alarm(0)  # Cancel the alarm
            except Exception as e:
                logger.error(f"Failed to cancel timeout: {e}")

        return response

    def _teardown_timeout(self, _exc=None):
        """Guarantee deadline ContextVar cleanup even on unhandled errors."""
        self._reset_deadline()
        if hasattr(signal, "SIGALRM"):
            try:
                signal.alarm(0)
            except ValueError:
                pass


def with_timeout(timeout_seconds=30):
    """
    Decorator to apply timeout to specific endpoints.

    Usage:
        @app.route('/slow-endpoint')
        @with_timeout(60)  # 60 second timeout
        def slow_endpoint():
            # Long-running operation
            pass

    Args:
        timeout_seconds: Timeout in seconds

    Returns:
        Decorated function with timeout
    """

    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            new_deadline = time.monotonic() + max(0.0, float(timeout_seconds))
            existing_deadline = _REQUEST_DEADLINE.get()
            effective_deadline = (
                min(existing_deadline, new_deadline)
                if existing_deadline is not None
                else new_deadline
            )
            token = _REQUEST_DEADLINE.set(effective_deadline)

            def _timeout_response(exc: TimeoutError):
                logger.error(f"Timeout in {f.__name__}: {str(exc)}")
                return jsonify(
                    {
                        "success": False,
                        "error": {
                            "code": "REQUEST_TIMEOUT",
                            "message": "Request took too long to process. Please try again.",
                        },
                    }
                ), 504  # Gateway Timeout

            if not hasattr(signal, "SIGALRM"):
                try:
                    result = f(*args, **kwargs)
                    check_request_deadline(
                        f"Request exceeded {timeout_seconds} second timeout"
                    )
                    return result
                except TimeoutError as e:
                    return _timeout_response(e)
                finally:
                    _REQUEST_DEADLINE.reset(token)

            def _sigalrm_handler(signum, frame):
                raise TimeoutError(f"Request exceeded {timeout_seconds} second timeout")

            old_handler = signal.signal(signal.SIGALRM, _sigalrm_handler)
            signal.alarm(timeout_seconds)

            try:
                result = f(*args, **kwargs)
            except TimeoutError as e:
                return _timeout_response(e)
            finally:
                # Cancel the alarm, restore old handler, and reset deadline
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old_handler)
                _REQUEST_DEADLINE.reset(token)

            return result

        return wrapper

    return decorator


def configure_gunicorn_timeout(app):
    """
    Configure gunicorn timeout via application config.

    For production deployments with gunicorn, add this to your
    gunicorn configuration:

        timeout = 30  # seconds
        graceful_timeout = 30

    Or run gunicorn with:
        gunicorn --timeout 30 --graceful-timeout 30 main:app

    Args:
        app: Flask application
    """
    timeout = app.config.get("REQUEST_TIMEOUT", 30)

    # Log the configuration
    logger.info(f"Request timeout configured: {timeout} seconds")
    logger.info(f"For gunicorn, use: --timeout {timeout} --graceful-timeout {timeout}")

    return timeout


# Export main classes and functions
__all__ = [
    "RequestTimeout",
    "TimeoutError",
    "with_timeout",
    "configure_gunicorn_timeout",
    "current_request_deadline",
    "remaining_request_timeout",
    "check_request_deadline",
]
