"""Resource-growth profiles and evaluation for installed application soaks."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
import hashlib
import json
import logging
import math
import os
import platform
import threading
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

logger = logging.getLogger(__name__)

SOAK_REPORT_SCHEMA = "dle.soak-report.v1"
DEFAULT_EVENT_LOOP_LAG_THRESHOLD_MS = 50.0
DEFAULT_EVENT_LOOP_LAG_INTERVAL_SECONDS = 0.02
INSTALLED_IMAGES = (
    "DataLogicEngine Desktop.exe",
    "resources/backend/DataLogic_Backend.exe",
    "resources/app.asar",
)


@dataclass(frozen=True, slots=True)
class EventLoopLagSample:
    """Single event-loop scheduling lag measurement."""

    timestamp: str
    lag_ms: float
    threshold_ms: float


class EventLoopLagWatchdog:
    """Detect asyncio event-loop stalls exceeding the configured lag threshold."""

    def __init__(
        self,
        *,
        threshold_ms: float = DEFAULT_EVENT_LOOP_LAG_THRESHOLD_MS,
        interval_seconds: float = DEFAULT_EVENT_LOOP_LAG_INTERVAL_SECONDS,
        max_breaches: int = 100,
        on_breach: Callable[[EventLoopLagSample], Any] | None = None,
    ) -> None:
        if (
            isinstance(threshold_ms, bool)
            or not math.isfinite(float(threshold_ms))
            or float(threshold_ms) <= 0.0
        ):
            raise ValueError("threshold_ms must be a positive finite number")
        if (
            isinstance(interval_seconds, bool)
            or not math.isfinite(float(interval_seconds))
            or float(interval_seconds) <= 0.0
        ):
            raise ValueError("interval_seconds must be a positive finite number")
        if isinstance(max_breaches, bool) or int(max_breaches) < 1:
            raise ValueError("max_breaches must be a positive integer")
        self.threshold_ms = float(threshold_ms)
        self.interval_seconds = float(interval_seconds)
        self._on_breach = on_breach
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._sample_count = 0
        self._breach_count = 0
        self._max_lag_ms = 0.0
        self._last_lag_ms = 0.0
        self._breaches: deque[EventLoopLagSample] = deque(maxlen=int(max_breaches))

    async def start(self) -> EventLoopLagWatchdog:
        """Start sampling on the currently running event loop."""
        if self._task is not None and not self._task.done():
            return self
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(
            self._watch_loop(), name="dle-event-loop-lag-watchdog"
        )
        return self

    async def _watch_loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            expected = time.perf_counter() + self.interval_seconds
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.interval_seconds
                )
                return
            except TimeoutError:
                pass
            lag_ms = max(0.0, (time.perf_counter() - expected) * 1000.0)
            self._record_sample(lag_ms)

    def _record_sample(self, lag_ms: float) -> EventLoopLagSample | None:
        self._sample_count += 1
        self._last_lag_ms = lag_ms
        if lag_ms > self._max_lag_ms:
            self._max_lag_ms = lag_ms
        if lag_ms <= self.threshold_ms:
            return None
        sample = EventLoopLagSample(
            timestamp=datetime.now(UTC).isoformat(),
            lag_ms=round(lag_ms, 3),
            threshold_ms=self.threshold_ms,
        )
        self._breach_count += 1
        self._breaches.append(sample)
        logger.warning(
            "Event loop lag watchdog breach: lag_ms=%.3f threshold_ms=%.3f",
            sample.lag_ms,
            sample.threshold_ms,
        )
        if self._on_breach is not None:
            self._on_breach(sample)
        return sample

    async def stop(self) -> None:
        """Stop and await the watchdog task so zero background tasks linger."""
        if self._stop_event is not None:
            self._stop_event.set()
        task = self._task
        self._task = None
        if task is None:
            return
        try:
            await task
        except asyncio.CancelledError:
            if not task.cancelled():
                raise

    def snapshot(self) -> dict[str, Any]:
        """Return a content-free snapshot of observed event-loop lag metrics."""
        return {
            "threshold_ms": self.threshold_ms,
            "interval_seconds": self.interval_seconds,
            "sample_count": self._sample_count,
            "breach_count": self._breach_count,
            "max_lag_ms": round(self._max_lag_ms, 3),
            "last_lag_ms": round(self._last_lag_ms, 3),
            "healthy": self._breach_count == 0,
            "recent_breaches": [asdict(item) for item in self._breaches],
        }

    async def __aenter__(self) -> EventLoopLagWatchdog:
        return await self.start()

    async def __aexit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        await self.stop()


@dataclass(frozen=True)
class SoakProfile:
    name: str
    required_duration_seconds: int
    sample_interval_seconds: int
    max_rss_growth_bytes: int
    max_thread_growth: int
    max_handle_growth: int
    max_child_process_growth: int
    max_log_growth_bytes: int
    max_support_archive_count: int = 5


SOAK_PROFILES = {
    "stress24": SoakProfile(
        name="stress24",
        required_duration_seconds=24 * 60 * 60,
        sample_interval_seconds=60,
        max_rss_growth_bytes=512 * 1024 * 1024,
        max_thread_growth=16,
        max_handle_growth=128,
        max_child_process_growth=0,
        max_log_growth_bytes=512 * 1024 * 1024,
    ),
    "idle72": SoakProfile(
        name="idle72",
        required_duration_seconds=72 * 60 * 60,
        sample_interval_seconds=300,
        max_rss_growth_bytes=256 * 1024 * 1024,
        max_thread_growth=8,
        max_handle_growth=64,
        max_child_process_growth=0,
        max_log_growth_bytes=256 * 1024 * 1024,
    ),
}


class InstalledObserver:
    """Observe only the installation holding the runtime, never the CLI process."""

    def __init__(self, runtime_root: Path, installed_root: Path, inventory: Path):
        self.root = runtime_root.resolve(strict=True)
        self.install = installed_root.resolve(strict=True)
        self.identity: tuple[int, ...] | None = None
        self.verified: dict[Path, tuple[int, int, int]] = {}
        raw = inventory.read_bytes()
        self.inventory_sha256 = hashlib.sha256(raw).hexdigest()
        payload = json.loads(raw)
        if payload["schema_version"] != "dle.release-content-inventory.v1":
            raise ValueError("installed_inventory_invalid")
        portable = [
            item for item in payload["inventories"] if item["label"] == "portable"
        ]
        if len(portable) != 1:
            raise ValueError("installed_inventory_invalid")
        self.hashes = {row["path"]: row["sha256"] for row in portable[0]["files"]}
        self.owner = self._owner()

    def _owner(self) -> dict[str, Any]:
        installation = json.loads(
            (self.root / "installation.json").read_text(encoding="utf-8")
        )
        owner = json.loads(
            (self.root / "runtime.owner.json").read_text(encoding="utf-8")
        )
        if (
            installation["installation_id"] != owner["installation_id"]
            or installation["version"] != owner["product_version"]
            or type(owner["pid"]) is not int
            or owner["pid"] in {0, os.getpid()}
        ):
            raise ValueError("installed_owner_mismatch")
        return owner

    def _verify_files(self) -> None:
        for relative in INSTALLED_IMAGES:
            file = self.install / relative
            status = file.stat()
            key = (status.st_ino, status.st_size, status.st_mtime_ns)
            if self.verified.get(file) == key:
                continue
            with file.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != self.hashes.get(
                    relative
                ):
                    raise ValueError("installed_inventory_mismatch")
            self.verified[file] = key

    def sample(self) -> dict[str, Any]:
        if self._owner() != self.owner:
            raise ValueError("installed_target_changed")
        self._verify_files()
        pid = self.owner["pid"]
        backend = _windows_process_measurements(pid)
        shell_pid = backend["parent_pid"]
        shell = _windows_process_measurements(shell_pid)
        if (
            Path(shell["image_path"]).resolve() != self.install / INSTALLED_IMAGES[0]
            or Path(backend["image_path"]).resolve()
            != self.install / INSTALLED_IMAGES[1]
            or pid not in shell["child_pids"]
            or shell["start_ticks"] > backend["start_ticks"]
        ):
            raise ValueError("installed_process_mismatch")
        identity = (pid, backend["start_ticks"], shell_pid, shell["start_ticks"])
        if self.identity is not None and self.identity != identity:
            raise ValueError("installed_target_changed")
        self.identity = identity
        tree = {pid: backend, shell_pid: shell}
        pending = [pid, shell_pid]
        while pending:
            parent = pending.pop()
            for child in tree[parent]["child_pids"]:
                if child in tree:
                    continue
                if child == os.getpid():
                    raise ValueError("observer_is_target")
                row = _windows_process_measurements(child)
                if (
                    row["parent_pid"] != parent
                    or row["start_ticks"] < tree[parent]["start_ticks"]
                ):
                    raise ValueError("installed_process_mismatch")
                tree[child] = row
                pending.append(child)
        return {
            "timestamp": datetime.now(UTC).isoformat(),
            "process_id": pid,
            "shell_pid": shell_pid,
            "backend_start_ticks": identity[1],
            "shell_start_ticks": identity[3],
            "inventory_sha256": self.inventory_sha256,
            "child_process_count": len(tree) - 1,
            **{
                key: sum(row[key] for row in tree.values())
                for key in ("rss_bytes", "thread_count", "handle_count")
            },
            "log_bytes": _directory_size(self.root / "logs", strict=True),
            "support_archive_count": _support_archive_count(
                self.root / "support-bundles"
            ),
            "sample_error": None,
        }


def read_load_counter(path: Path, backend_pid: int, interval: float) -> int:
    """Read the local stress driver's monotonically increasing completion count."""
    row = json.loads(path.read_text(encoding="utf-8"))
    count = row["completed_requests"]
    if (
        row["backend_pid"] != backend_pid
        or type(count) is not int
        or count < 0
        or not 0 <= time.time() - float(row["timestamp"]) <= interval
    ):
        raise ValueError("stress_driver_observation_invalid")
    return count


def continuous_installed_observation(
    profile: SoakProfile, samples: list[dict[str, Any]]
) -> bool:
    if len(samples) < 2 or any(row.get("sample_error") for row in samples):
        return False
    if (
        samples[-1]["elapsed_seconds"] - samples[0]["elapsed_seconds"]
        < profile.required_duration_seconds
    ):
        return False
    previous = samples[0]
    for row in samples[1:]:
        gap = row["elapsed_seconds"] - previous["elapsed_seconds"]
        if not 0 < gap <= profile.sample_interval_seconds * 1.25:
            return False
        if profile.name == "stress24" and gap >= profile.sample_interval_seconds * 0.5:
            if row.get("workload_total", 0) <= previous.get("workload_total", 0):
                return False
        previous = row
    return True


def collect_resource_sample(runtime_root: str | Path) -> dict[str, Any]:
    """Collect content-free local resource measurements for one process."""
    root = Path(runtime_root).resolve()
    sample: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "process_id": os.getpid(),
        "rss_bytes": None,
        "thread_count": None,
        "handle_count": None,
        "child_process_count": None,
        "log_bytes": _directory_size(root / "logs"),
        "support_archive_count": _support_archive_count(root / "support-bundles"),
        "sample_error": None,
    }
    try:
        import psutil

        process = psutil.Process()
        sample.update(
            {
                "rss_bytes": int(process.memory_info().rss),
                "thread_count": int(process.num_threads()),
                "handle_count": int(process.num_handles())
                if hasattr(process, "num_handles")
                else None,
                "child_process_count": len(process.children(recursive=True)),
            }
        )
    except ImportError:
        try:
            sample.update(_native_process_measurements())
        except Exception:  # noqa: BLE001 - outer observation boundary must not crash runtime
            sample["sample_error"] = "process_resource_observation_failed"
    except Exception:  # noqa: BLE001 - outer observation boundary must not crash runtime
        sample["sample_error"] = "process_resource_observation_failed"
    return sample


def evaluate_soak(
    profile: SoakProfile,
    samples: list[dict[str, Any]],
    *,
    observed_duration_seconds: float,
    installed_application: bool,
) -> dict[str, Any]:
    """Evaluate bounded growth without upgrading short runs into soak proof."""
    checks: dict[str, dict[str, Any]] = {}
    complete_duration = observed_duration_seconds >= profile.required_duration_seconds
    checks["required_duration"] = {
        "passed": complete_duration,
        "observed": round(observed_duration_seconds, 3),
        "limit": profile.required_duration_seconds,
    }
    checks["sample_integrity"] = {
        "passed": len(samples) >= 2
        and all(not item.get("sample_error") for item in samples),
        "observed": len(samples),
        "limit": "at_least_2_error_free_samples",
    }

    _growth_check(checks, samples, "rss_bytes", profile.max_rss_growth_bytes)
    _growth_check(checks, samples, "thread_count", profile.max_thread_growth)
    _growth_check(checks, samples, "handle_count", profile.max_handle_growth)
    _growth_check(
        checks,
        samples,
        "child_process_count",
        profile.max_child_process_growth,
    )
    _growth_check(checks, samples, "log_bytes", profile.max_log_growth_bytes)
    archive_counts = [item.get("support_archive_count") for item in samples]
    checks["support_archive_count"] = {
        "passed": bool(archive_counts)
        and all(
            isinstance(value, int) and value <= profile.max_support_archive_count
            for value in archive_counts
        ),
        "observed": max(
            (value for value in archive_counts if isinstance(value, int)),
            default=None,
        ),
        "limit": profile.max_support_archive_count,
    }

    resource_checks_passed = all(
        result["passed"]
        for name, result in checks.items()
        if name != "required_duration"
    )
    qualifies_cp13_e = bool(
        installed_application and complete_duration and resource_checks_passed
    )
    return {
        "schema_version": SOAK_REPORT_SCHEMA,
        "profile": asdict(profile),
        "generated_at": datetime.now(UTC).isoformat(),
        "installed_application": installed_application,
        "observed_duration_seconds": round(observed_duration_seconds, 3),
        "sample_count": len(samples),
        "checks": checks,
        "resource_checks_passed": resource_checks_passed,
        "qualifies_cp13_e": qualifies_cp13_e,
        "status": "qualified" if qualifies_cp13_e else "engineering_observation_only",
        "samples": samples,
    }


def _growth_check(
    checks: dict[str, dict[str, Any]],
    samples: list[dict[str, Any]],
    field: str,
    limit: int,
) -> None:
    values = [item.get(field) for item in samples]
    numeric = [value for value in values if isinstance(value, int)]
    growth = max((value - numeric[0] for value in numeric), default=None)
    checks[f"{field}_growth"] = {
        "passed": len(numeric) == len(samples)
        and len(numeric) >= 2
        and growth is not None
        and growth <= limit,
        "observed": growth,
        "limit": limit,
    }


def _directory_size(path: Path, *, strict: bool = False) -> int:
    if not path.is_dir():
        return 0
    total = 0
    for candidate in path.rglob("*"):
        try:
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            if strict:
                raise
            continue
    return total


def _support_archive_count(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(
        1
        for candidate in path.iterdir()
        if candidate.is_file()
        and candidate.name.startswith("support_bundle_")
        and candidate.suffix in {".zip", ".enc"}
    )


def _native_process_measurements() -> dict[str, int | None]:
    if platform.system() == "Windows":
        return _windows_process_measurements()
    proc_root = Path("/proc")
    if proc_root.is_dir():
        return _proc_process_measurements(proc_root)
    return {
        "rss_bytes": None,
        "thread_count": threading.active_count(),
        "handle_count": None,
        "child_process_count": None,
    }


def _windows_process_measurements(target_pid: int | None = None) -> dict[str, Any]:
    import ctypes
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("page_fault_count", wintypes.DWORD),
            ("peak_working_set_size", ctypes.c_size_t),
            ("working_set_size", ctypes.c_size_t),
            ("quota_peak_paged_pool_usage", ctypes.c_size_t),
            ("quota_paged_pool_usage", ctypes.c_size_t),
            ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
            ("quota_non_paged_pool_usage", ctypes.c_size_t),
            ("pagefile_usage", ctypes.c_size_t),
            ("peak_pagefile_usage", ctypes.c_size_t),
        ]

    class ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetProcessHandleCount.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetProcessHandleCount.restype = wintypes.BOOL
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessEntry32W),
    ]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessEntry32W),
    ]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    process_id = os.getpid() if target_pid is None else target_pid
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    process_handle = kernel32.OpenProcess(0x0410, False, process_id)
    if not process_handle:
        raise OSError(ctypes.get_last_error(), "Process observation unavailable")
    try:
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(
            process_handle, ctypes.byref(counters), counters.cb
        ):
            raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
        handle_count = wintypes.DWORD()
        if not kernel32.GetProcessHandleCount(
            process_handle, ctypes.byref(handle_count)
        ):
            raise OSError(ctypes.get_last_error(), "GetProcessHandleCount failed")
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        image = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(image))
        if not kernel32.QueryFullProcessImageNameW(
            process_handle, 0, image, ctypes.byref(size)
        ):
            raise OSError(ctypes.get_last_error(), "Process identity unavailable")
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            *([ctypes.POINTER(wintypes.FILETIME)] * 4),
        ]
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(
            process_handle, *(ctypes.byref(item) for item in times)
        ):
            raise OSError(ctypes.get_last_error(), "Process start unavailable")
        started = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(process_handle)

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    invalid_handle = wintypes.HANDLE(-1).value
    if snapshot == invalid_handle:
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
    thread_count = 0
    parent_pid = None
    child_pids = []
    try:
        entry = ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        available = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while available:
            if entry.th32ProcessID == process_id:
                thread_count = int(entry.cntThreads)
                parent_pid = int(entry.th32ParentProcessID)
            if entry.th32ParentProcessID == process_id:
                child_pids.append(int(entry.th32ProcessID))
            available = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    if parent_pid is None:
        raise OSError("Process exited during observation")
    return {
        "rss_bytes": int(counters.working_set_size),
        "thread_count": thread_count,
        "handle_count": int(handle_count.value),
        "child_process_count": len(child_pids),
        **(
            {
                "image_path": image.value,
                "start_ticks": started,
                "parent_pid": parent_pid,
                "child_pids": child_pids,
            }
            if target_pid is not None
            else {}
        ),
    }


def _proc_process_measurements(proc_root: Path) -> dict[str, int | None]:
    process_id = os.getpid()
    statm = (proc_root / "self" / "statm").read_text(encoding="ascii").split()
    # os.sysconf is POSIX-only; typeshed omits it when checking as Windows.
    page_size = cast(Any, os).sysconf("SC_PAGE_SIZE")
    rss_bytes = int(statm[1]) * int(page_size)
    status_lines = (
        (proc_root / "self" / "status").read_text(encoding="ascii").splitlines()
    )
    thread_count = next(
        int(line.split(":", 1)[1].strip())
        for line in status_lines
        if line.startswith("Threads:")
    )
    child_count = 0
    for candidate in proc_root.iterdir():
        if not candidate.name.isdigit():
            continue
        try:
            fields = (candidate / "stat").read_text(encoding="ascii").split()
            if int(fields[3]) == process_id:
                child_count += 1
        except (OSError, ValueError, IndexError):
            continue
    return {
        "rss_bytes": rss_bytes,
        "thread_count": thread_count,
        "handle_count": len(list((proc_root / "self" / "fd").iterdir())),
        "child_process_count": child_count,
    }
