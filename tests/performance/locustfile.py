from collections import defaultdict
from collections.abc import Sequence
import ctypes
from statistics import fmean, quantiles
import sys
from threading import Lock
from time import perf_counter

try:  # pragma: no cover - optional dependency
    from locust import HttpUser, between, task
except ImportError:  # pragma: no cover - keep pytest happy without locust
    HttpUser = object

    def task(func_or_weight):
        if callable(func_or_weight):
            return func_or_weight
        return lambda func: func

    def between(*_args, **_kwargs):
        return lambda: None


CANONICAL_LAYERS: tuple[str, ...] = tuple(f"L{idx}" for idx in range(1, 11))


def summarize_latency_ms(samples_ms: Sequence[float]) -> dict[str, float | int]:
    """Return min, p50, p95, p99, max, and mean latency summary in ms."""
    values = [float(v) for v in samples_ms]
    if not values:
        return {
            "n": 0,
            "min": 0.0,
            "p50": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "max": 0.0,
            "mean": 0.0,
        }
    if len(values) == 1:
        val = round(values[0], 3)
        return {
            "n": 1,
            "min": val,
            "p50": val,
            "p95": val,
            "p99": val,
            "max": val,
            "mean": val,
        }
    points = quantiles(values, n=100, method="inclusive")
    return {
        "n": len(values),
        "min": round(min(values), 3),
        "p50": round(points[49], 3),
        "p95": round(points[94], 3),
        "p99": round(points[98], 3),
        "max": round(max(values), 3),
        "mean": round(fmean(values), 3),
    }


def current_rss_bytes() -> dict[str, int]:
    """Return current and peak RSS bytes using OS APIs (no extra dependency)."""
    if sys.platform == "win32":
        import ctypes.wintypes as wintypes

        class _ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.K32GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        if not kernel32.K32GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise OSError(ctypes.get_last_error(), "K32GetProcessMemoryInfo failed")
        return {
            "current": int(counters.WorkingSetSize),
            "peak": int(counters.PeakWorkingSetSize),
        }

    import resource

    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    scale = 1 if sys.platform == "darwin" else 1024
    value = int(max_rss * scale)
    return {"current": value, "peak": value}


class GovernedLoopMetrics:
    """Thread-safe collector for L1-L10 latency, p95/p99, RSS, and SQL counts."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._request_latencies_ms: list[float] = []
        self._layer_latencies_ms: dict[str, list[float]] = defaultdict(list)
        self._sql_query_count = 0
        self._rss_snapshots: list[dict[str, int]] = []

    def record_request(self, duration_ms: float) -> None:
        with self._lock:
            self._request_latencies_ms.append(float(duration_ms))

    def record_layer(self, layer_id: str, duration_ms: float) -> None:
        if layer_id not in CANONICAL_LAYERS:
            return
        with self._lock:
            self._layer_latencies_ms[layer_id].append(float(duration_ms))

    def record_sql_queries(self, count: int) -> None:
        with self._lock:
            self._sql_query_count += int(count)

    def snapshot_rss(self) -> dict[str, int]:
        snap = current_rss_bytes()
        with self._lock:
            self._rss_snapshots.append(snap)
        return snap

    def summary(self) -> dict[str, object]:
        with self._lock:
            req = list(self._request_latencies_ms)
            layers = {
                layer: summarize_latency_ms(self._layer_latencies_ms[layer])
                for layer in CANONICAL_LAYERS
                if self._layer_latencies_ms[layer]
            }
            sql_total = self._sql_query_count
            rss_snaps = list(self._rss_snapshots)
        latest_rss = rss_snaps[-1] if rss_snaps else current_rss_bytes()
        peak_rss = max((snap["peak"] for snap in rss_snaps), default=latest_rss["peak"])
        return {
            "request_latency_ms": summarize_latency_ms(req),
            "layer_latency_ms": layers,
            "sql_query_count": sql_total,
            "rss_bytes": {"current": latest_rss["current"], "peak": peak_rss},
        }


METRICS = GovernedLoopMetrics()


class BasicUser(HttpUser):
    wait_time = between(1, 5)

    @task
    def load_homepage(self):
        # This method is invoked by Locust when installed; placeholder for CI scaffolding
        if hasattr(self, "client"):
            self.client.get("/")


class GovernedWorkflowUser(HttpUser):
    """Locust user capturing L1-L10 latency, SQL query counts, and RSS snapshots."""

    wait_time = between(1, 3)

    @task(2)
    def check_health(self):
        if not hasattr(self, "client"):
            return
        started = perf_counter()
        response = self.client.get("/api/v1/health")
        METRICS.record_request((perf_counter() - started) * 1000.0)
        sql_header = response.headers.get("X-SQL-Query-Count")
        if sql_header and sql_header.isdigit():
            METRICS.record_sql_queries(int(sql_header))
        METRICS.snapshot_rss()

    @task(1)
    def record_governed_run(self):
        if not hasattr(self, "client"):
            return
        started = perf_counter()
        response = self.client.post(
            "/api/v1/gateway/runs",
            json={
                "virtual_model": "dle-standard",
                "messages": [
                    {"role": "user", "content": "Summarize the inventory evidence."}
                ],
                "max_tokens": 128,
            },
        )
        METRICS.record_request((perf_counter() - started) * 1000.0)
        sql_header = response.headers.get("X-SQL-Query-Count")
        if sql_header and sql_header.isdigit():
            METRICS.record_sql_queries(int(sql_header))
        payload = (
            response.json()
            if response.headers.get("Content-Type", "").startswith("application/json")
            else {}
        )
        if isinstance(payload, dict):
            for stage in payload.get("trace", ()):
                if isinstance(stage, dict) and stage.get("duration_ms") is not None:
                    layer_idx = stage.get("layer_index")
                    if isinstance(layer_idx, int) and 1 <= layer_idx <= 10:
                        METRICS.record_layer(
                            f"L{layer_idx}", float(stage["duration_ms"])
                        )
        METRICS.snapshot_rss()
