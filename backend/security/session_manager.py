"""
Session Security Manager

Provides enhanced session management including:
- Redis-based session storage
- Session rotation
- Concurrent session limits
- Session invalidation on security events
"""

import os
import redis
import logging
from datetime import datetime, timedelta, UTC
from typing import Optional, List, Dict
from flask import session
from flask_session import Session
from backend.storage.runtime_endpoints import runtime_redis_url
from core.security.egress_guard import loopback_service_url

logger = logging.getLogger(__name__)


class SessionStoreError(RuntimeError):
    """Raised when Redis-backed session metadata operations fail."""


def _decode_redis_str(value: str | bytes) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _decode_redis_hash(raw: dict) -> Dict[str, str]:
    return {_decode_redis_str(key): _decode_redis_str(val) for key, val in raw.items()}


class SessionManager:
    """Enhanced session management with Redis backend"""

    # Configuration
    MAX_CONCURRENT_SESSIONS = 3
    SESSION_ROTATION_INTERVAL = timedelta(minutes=5)

    def __init__(self, app=None, redis_client=None):
        """
        Initialize session manager.

        Args:
            app: Flask application instance
            redis_client: Optional Redis client (will create one if not provided)
        """
        self.app = app
        self.redis_client = redis_client

        if app:
            self.init_app(app)

    def init_app(self, app):
        """
        Initialize session management with a Flask app.

        Args:
            app: Flask application instance
        """
        self.app = app
        # Configure Redis connection
        if not self.redis_client:
            # init_app runs before a Flask application context exists. Resolve
            # the supervisor-owned endpoint from the supplied app first so a
            # retained legacy REDIS_URL can never capture desktop sessions.
            redis_url = loopback_service_url(
                app.config.get("DLE_REDIS_URL") or runtime_redis_url(),
                schemes=frozenset({"redis", "rediss"}),
            )
            self.redis_client = redis.from_url(
                redis_url,
                # Flask-Session stores binary payloads; UTF-8 decoding causes crashes.
                decode_responses=False,
                socket_connect_timeout=5,
                socket_timeout=5,
            )

        # Configure Flask-Session for Redis storage
        app.config["SESSION_TYPE"] = "redis"
        app.config["SESSION_REDIS"] = self.redis_client
        app.config["SESSION_PERMANENT"] = True
        app.config["SESSION_USE_SIGNER"] = True
        app.config["SESSION_KEY_PREFIX"] = "session:"
        app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
            minutes=int(os.environ.get("SESSION_LIFETIME_MINUTES", 15))
        )

        # Initialize Flask-Session
        Session(app)

        # Register session rotation check
        @app.before_request
        def check_session_rotation():
            """Check if session needs rotation"""
            if "user_id" in session or "_user_id" in session:
                last_rotation = session.get("last_rotation")
                if last_rotation:
                    last_rotation = datetime.fromisoformat(last_rotation)
                    if (
                        datetime.now(UTC) - last_rotation
                        > self.SESSION_ROTATION_INTERVAL
                    ):
                        self.rotate_session()
                else:
                    # First time, set rotation timestamp
                    session["last_rotation"] = datetime.now(UTC).isoformat()

        logger.info("Session manager initialized with Redis backend")

    def rotate_session(self):
        """
        Rotate session ID while preserving session data.

        This helps prevent session fixation attacks.
        """
        # Flask-Session owns the storage key outside the session dictionary.
        # Retire it before advancing the timer so a failed deletion propagates.
        if self.app is not None:
            self.app.session_interface.regenerate(session)
            logger.debug("Server-side session ID regenerated")

        session["last_rotation"] = datetime.now(UTC).isoformat()
        session.modified = True

    def get_user_sessions(self, user_id: int) -> List[str]:
        """
        Get all active session IDs for a user.

        Args:
            user_id: User ID

        Returns:
            List of session IDs
        """
        try:
            key = f"user_sessions:{user_id}"
            sessions = self.redis_client.smembers(key)
            return [_decode_redis_str(sid) for sid in sessions] if sessions else []
        except redis.RedisError as e:
            logger.error(f"Error getting user sessions: {str(e)}")
            raise SessionStoreError("Failed to read user sessions from Redis") from e

    def add_user_session(self, user_id: int, session_id: str):
        """
        Track a new session for a user.

        Args:
            user_id: User ID
            session_id: Session ID
        """
        try:
            key = f"user_sessions:{user_id}"
            now_iso = datetime.now(UTC).isoformat()

            # Add session to user's session set
            self.redis_client.sadd(key, session_id)

            # Set expiry on the set (cleanup old entries)
            self.redis_client.expire(key, 86400)  # 24 hours

            # Store session metadata
            meta_key = f"session_meta:{session_id}"
            self.redis_client.hset(
                meta_key,
                mapping={
                    "user_id": str(user_id),
                    "created_at": now_iso,
                    "last_activity": now_iso,
                },
            )
            self.redis_client.expire(meta_key, 86400)

            # Enforce concurrent session limit
            self.enforce_session_limit(user_id)

        except redis.RedisError as e:
            logger.error(f"Error adding user session: {str(e)}")
            raise SessionStoreError("Failed to add user session in Redis") from e

    def remove_user_session(self, user_id: int, session_id: str):
        """
        Remove a session from user's active sessions.

        Args:
            user_id: User ID
            session_id: Session ID
        """
        try:
            key = f"user_sessions:{user_id}"
            self.redis_client.srem(key, session_id)

            # Remove session metadata
            meta_key = f"session_meta:{session_id}"
            self.redis_client.delete(meta_key)

        except redis.RedisError as e:
            logger.error(f"Error removing user session: {str(e)}")
            raise SessionStoreError("Failed to remove user session from Redis") from e

    def enforce_session_limit(self, user_id: int):
        """
        Enforce maximum concurrent sessions per user.

        Args:
            user_id: User ID
        """
        try:
            sessions = self.get_user_sessions(user_id)

            if len(sessions) > self.MAX_CONCURRENT_SESSIONS:
                # Get session metadata to find oldest sessions
                session_ages = []
                for sid in sessions:
                    meta_key = f"session_meta:{sid}"
                    raw_meta = self.redis_client.hgetall(meta_key)
                    if raw_meta:
                        meta = _decode_redis_hash(raw_meta)
                        raw_created_at = meta.get("created_at")
                        if not raw_created_at:
                            raise SessionStoreError(
                                f"Session metadata missing created_at for {sid}"
                            )
                        created_at = datetime.fromisoformat(raw_created_at)
                        session_ages.append((sid, created_at))

                # Sort by age (oldest first)
                session_ages.sort(key=lambda x: x[1])

                # Remove oldest sessions
                sessions_to_remove = len(sessions) - self.MAX_CONCURRENT_SESSIONS
                for i in range(min(sessions_to_remove, len(session_ages))):
                    old_session_id = session_ages[i][0]
                    self.invalidate_session(old_session_id)
                    logger.info(
                        f"Removed old session for user {user_id} (limit enforcement)"
                    )

        except redis.RedisError as e:
            logger.error(f"Error enforcing session limit: {str(e)}")
            raise SessionStoreError("Failed to enforce session limit in Redis") from e

    def invalidate_session(self, session_id: str):
        """
        Invalidate a specific session.

        Args:
            session_id: Session ID to invalidate
        """
        try:
            # Get user ID from session metadata
            meta_key = f"session_meta:{session_id}"
            raw_meta = self.redis_client.hgetall(meta_key)

            if raw_meta:
                meta = _decode_redis_hash(raw_meta)
                user_id = meta.get("user_id")
                if user_id:
                    self.remove_user_session(int(user_id), session_id)

            # Delete the session from Redis
            session_key = f"session:{session_id}"
            self.redis_client.delete(session_key)

            logger.info(f"Session invalidated: {session_id}")

        except redis.RedisError as e:
            logger.error(f"Error invalidating session: {str(e)}")
            raise SessionStoreError("Failed to invalidate session in Redis") from e

    def invalidate_all_user_sessions(self, user_id: int, except_current: bool = False):
        """
        Invalidate all sessions for a user.

        Args:
            user_id: User ID
            except_current: If True, keep the current session active
        """
        try:
            sessions = self.get_user_sessions(user_id)
            current_session_id = session.get("session_id") if except_current else None

            for session_id in sessions:
                if session_id != current_session_id:
                    self.invalidate_session(session_id)

            logger.info(f"Invalidated all sessions for user {user_id}")

        except redis.RedisError as e:
            logger.error(f"Error invalidating user sessions: {str(e)}")
            raise SessionStoreError(
                "Failed to invalidate user sessions in Redis"
            ) from e

    def get_session_info(self, session_id: str) -> Optional[Dict[str, str]]:
        """
        Get session metadata.

        Args:
            session_id: Session ID

        Returns:
            Dictionary of session metadata or None
        """
        try:
            meta_key = f"session_meta:{session_id}"
            meta = self.redis_client.hgetall(meta_key)
            return _decode_redis_hash(meta) if meta else None

        except redis.RedisError as e:
            logger.error(f"Error getting session info: {str(e)}")
            raise SessionStoreError("Failed to read session info from Redis") from e

    def update_session_activity(self, session_id: str):
        """
        Update last activity timestamp for a session.

        Args:
            session_id: Session ID
        """
        try:
            meta_key = f"session_meta:{session_id}"
            self.redis_client.hset(
                meta_key, "last_activity", datetime.now(UTC).isoformat()
            )

        except redis.RedisError as e:
            logger.error(f"Error updating session activity: {str(e)}")
            raise SessionStoreError("Failed to update session activity in Redis") from e

    @staticmethod
    def on_password_change(user_id: int):
        """
        Handle session invalidation when password changes.

        Args:
            user_id: User ID whose password changed
        """
        from flask import current_app

        session_manager = current_app.extensions.get("session_manager")

        if session_manager:
            # Invalidate all sessions except current
            session_manager.invalidate_all_user_sessions(user_id, except_current=True)
            logger.info(
                f"Sessions invalidated for user {user_id} due to password change"
            )

    @staticmethod
    def on_account_locked(user_id: int):
        """
        Handle session invalidation when account is locked.

        Args:
            user_id: User ID whose account was locked
        """
        from flask import current_app

        session_manager = current_app.extensions.get("session_manager")

        if session_manager:
            # Invalidate all sessions including current
            session_manager.invalidate_all_user_sessions(user_id, except_current=False)
            logger.info(
                f"All sessions invalidated for user {user_id} due to account lock"
            )


def configure_session_manager(app, redis_client=None):
    """
    Configure session manager for a Flask application.

    Args:
        app: Flask application instance
        redis_client: Optional Redis client

    Example:
        from flask import Flask
        from backend.security.session_manager import configure_session_manager

        app = Flask(__name__)
        configure_session_manager(app)
    """
    session_manager = SessionManager(app, redis_client)
    app.extensions["session_manager"] = session_manager
    logger.info("Session manager configured")
    return session_manager
