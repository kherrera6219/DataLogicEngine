"""Restrictive per-user ACL helpers shared by core and backend modules."""

from __future__ import annotations

import csv
import io
import os
import platform
import subprocess
from pathlib import Path

SYSTEM_SID = "S-1-5-18"
BROAD_ACCESS_SIDS = (
    "S-1-1-0",  # Everyone
    "S-1-5-11",  # NT AUTHORITY\Authenticated Users
    "S-1-5-32-545",  # BUILTIN\Users
)
BROAD_ACCESS_MARKERS = (
    "everyone",
    "authenticated users",
    "builtin\\users",
    "s-1-1-0",
    "s-1-5-11",
    "s-1-5-32-545",
)

_OS_KEYS = frozenset(
    """ALLUSERSPROFILE APPDATA COMMONPROGRAMFILES COMPUTERNAME COMSPEC HOME
    HOMEDRIVE HOMEPATH LANG LOCALAPPDATA LOGONSERVER NUMBER_OF_PROCESSORS
    OS PATH PATHEXT PROCESSOR_ARCHITECTURE PROGRAMDATA PROGRAMFILES
    PROGRAMFILES(X86) PROGRAMW6432 PSMODULEPATH PUBLIC SYSTEMDRIVE SYSTEMROOT
    TEMP TMP TMPDIR USERDOMAIN USERNAME USERPROFILE WINDIR XDG_CONFIG_HOME
    XDG_DATA_HOME XDG_RUNTIME_DIR""".split()
)


def helper_environment() -> dict[str, str]:
    """Return a minimal OS environment for local helper subprocesses."""
    return {key: value for key, value in os.environ.items() if key.upper() in _OS_KEYS}


def _current_user_sid() -> str:
    result = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"],
        env=helper_environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    rows = list(csv.reader(io.StringIO(result.stdout.strip())))
    if not rows or len(rows[0]) < 2 or not rows[0][1].strip():
        raise RuntimeError("Unable to resolve the current Windows user SID")
    return rows[0][1].strip()


def ensure_restricted_user_acl(
    target: str | os.PathLike[str], *, required: bool = False
) -> bool:
    """Restrict a file/directory to the current user and LocalSystem.

    On non-Windows development hosts, owner-only POSIX permissions are applied.
    Production callers can set ``required=True`` to fail closed on ACL errors.
    """
    path = Path(target).resolve()
    try:
        if platform.system() != "Windows":
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
            return False

        user_sid = _current_user_sid()
        user_grant = f"*{user_sid}:{'(OI)(CI)' if path.is_dir() else ''}F"
        system_grant = f"*{SYSTEM_SID}:{'(OI)(CI)' if path.is_dir() else ''}F"
        remove_args: list[str] = []
        for broad_sid in BROAD_ACCESS_SIDS:
            remove_args.extend(["/remove:g", f"*{broad_sid}"])
        subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                *remove_args,
                "/grant:r",
                user_grant,
                "/grant:r",
                system_grant,
            ],
            env=helper_environment(),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        verify = subprocess.run(
            ["icacls", str(path)],
            env=helper_environment(),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = verify.stdout.lower()
        if any(marker in output for marker in BROAD_ACCESS_MARKERS):
            raise RuntimeError(
                f"Broad-access ACE remained after ACL hardening on {path.name}"
            )
        return True
    except Exception as exc:
        if required:
            raise RuntimeError(
                f"Unable to apply a restrictive Windows ACL to {path.name}"
            ) from exc
        return False
