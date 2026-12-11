"""Least-privilege runtime check (CR-C4).

DataLogicEngine needs local administrator rights only to install (the NSIS
installer is per-machine). The backend itself runs as the signed-in Windows
user: its runtime state lives under that user's ``%APPDATA%`` profile, the
listener binds loopback only, and the data plane runs rootless containers.

``check_runtime_privilege`` reports whether the current process holds more
privilege than that. An elevated process gets a prominent startup warning; it
is not refused, because an owner may have a legitimate one-off reason. When the
elevation state cannot be determined the result says so explicitly and a
warning is logged as well: an unknown state is never reported as "not
elevated". See ``docs/DEPLOYMENT_HARDENING.md``.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

PrivilegeState = Literal["standard", "elevated", "unknown"]

ELEVATED_WARNING = (
    "SECURITY WARNING: DataLogicEngine is running with administrator/root "
    "privileges. It does not need them after installation. Run it as a standard "
    "user; see docs/DEPLOYMENT_HARDENING.md."
)
UNKNOWN_WARNING = (
    "SECURITY WARNING: DataLogicEngine could not determine whether it is "
    "running with administrator/root privileges ({reason}). Confirm it runs as a "
    "standard user; see docs/DEPLOYMENT_HARDENING.md."
)


@dataclass(frozen=True)
class PrivilegeCheckResult:
    state: PrivilegeState
    platform: str
    reason: str | None = None


def _windows_is_elevated() -> bool:
    import ctypes

    # IsUserAnAdmin is true only for an elevated (full administrator) token, so
    # an administrator account running un-elevated under UAC reports False.
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _posix_is_elevated() -> bool:
    if sys.platform == "win32":
        raise RuntimeError("POSIX elevation probe is not available on Windows")
    return os.geteuid() == 0


def default_probe() -> Callable[[], bool]:
    return _windows_is_elevated if sys.platform == "win32" else _posix_is_elevated


def detect_privilege(
    probe: Callable[[], bool] | None = None, *, platform: str | None = None
) -> PrivilegeCheckResult:
    platform_name = sys.platform if platform is None else platform
    elevated_probe = default_probe() if probe is None else probe
    try:
        elevated = elevated_probe()
    except (OSError, AttributeError, ImportError) as exc:
        return PrivilegeCheckResult("unknown", platform_name, type(exc).__name__)
    return PrivilegeCheckResult("elevated" if elevated else "standard", platform_name)


def check_runtime_privilege(
    logger: logging.Logger | None = None,
    probe: Callable[[], bool] | None = None,
    *,
    platform: str | None = None,
) -> PrivilegeCheckResult:
    """Detect elevation and log a warning when it is elevated or unknown."""
    log = logging.getLogger(__name__) if logger is None else logger
    result = detect_privilege(probe, platform=platform)
    if result.state == "elevated":
        log.warning(ELEVATED_WARNING)
    elif result.state == "unknown":
        log.warning(UNKNOWN_WARNING.format(reason=result.reason))
    else:
        log.info("Runtime privilege check: running as a standard user.")
    return result
