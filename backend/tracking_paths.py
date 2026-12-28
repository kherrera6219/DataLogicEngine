"""Resolve the local JSONL directory for optional MLflow trackers."""

from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from core.security.egress_guard import require_local_tracking_uri


def local_tracking_directory(uri: str) -> Path:
    """Convert file URIs once, leaving ordinary filesystem paths literal."""
    require_local_tracking_uri(uri)
    if not uri.lower().startswith("file:"):
        return Path(uri)
    path = url2pathname(urlsplit(uri).path)
    require_local_tracking_uri(path)
    return Path(path)
