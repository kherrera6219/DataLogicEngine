# ruff: noqa: E402
"""
Flask extensions initialization module.

This module initializes Flask extensions to avoid circular imports.
All extensions should be initialized here and imported by other modules.
"""

from typing import TYPE_CHECKING, ClassVar, cast

from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from flask_migrate import Migrate
from sqlalchemy.orm import DeclarativeBase
from flask_caching import Cache
from flask_compress import Compress
from flask_cors import CORS
from flask import current_app
from werkzeug.local import LocalProxy


if TYPE_CHECKING:
    from flask_sqlalchemy.query import Query

    from backend.security.audit_logger import AuditLogger
    from backend.security.encryption_manager import EncryptionManager


class Base(DeclarativeBase):
    if TYPE_CHECKING:
        # Flask-SQLAlchemy adds this query property to db.Model at runtime.
        query: ClassVar[Query]


db = SQLAlchemy(model_class=Base)

# db.Model is created at runtime, so mypy cannot use it as a base class.
# Models subclass this name instead; at runtime it is exactly db.Model.
if TYPE_CHECKING:
    Model = Base
else:
    Model = db.Model

# Security & Performance: Enable SQLite WAL mode and Foreign Keys
from sqlalchemy import event
from sqlalchemy.engine import Engine


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable WAL mode and Foreign Keys for SQLite connections."""
    # Check if we are really dealing with a sqlite3 connection
    if type(dbapi_connection).__module__ == "sqlite3":
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
        except Exception:
            pass


login_manager = LoginManager()
csrf = CSRFProtect()
migrate = Migrate()
cache = Cache()
compress = Compress()
cors = CORS()


def _current_audit_logger():
    """Resolve the audit logger owned by the active application instance."""
    return current_app.extensions["dle_audit_logger"]


def _current_encryption_manager():
    """Resolve the encryption manager owned by the active application instance."""
    return current_app.extensions["dle_encryption_manager"]


# Compatibility proxies keep model/route imports side-effect free. The concrete
# services are created by app.create_app under an application-owned runtime path.
# The casts only inform mypy which service each proxy forwards to.
audit_logger = cast("AuditLogger", LocalProxy(_current_audit_logger))
encryption_manager = cast("EncryptionManager", LocalProxy(_current_encryption_manager))

login_manager.login_message = "Please log in to access this page"
login_manager.login_message_category = "info"

# Initialize Limiter with key_func but deferred app init
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
