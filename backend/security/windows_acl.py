"""Restrictive per-user ACL helpers for Windows-owned runtime files."""

from __future__ import annotations

import csv
import io
import os
import platform
import subprocess
from pathlib import Path

from backend.child_environment import helper_environment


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
        if not verify_restricted_user_acl(path):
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


def verify_restricted_user_acl(target: str | os.PathLike[str]) -> bool:
    """Verify the runtime root does not grant broad Windows-principal access."""
    path = Path(target).resolve()
    if platform.system() != "Windows":
        return False
    try:
        user = (
            subprocess.run(
                ["whoami"],
                env=helper_environment(),
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            .stdout.strip()
            .lower()
        )
        user_sid = _current_user_sid().lower()
        result = subprocess.run(
            ["icacls", str(path)],
            env=helper_environment(),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        return False
    output = result.stdout.lower()
    if any(marker in output for marker in BROAD_ACCESS_MARKERS):
        return False
    system_present = "nt authority\\system" in output or SYSTEM_SID.lower() in output
    owner_present = bool(user and user in output) or user_sid in output
    return system_present and owner_present
