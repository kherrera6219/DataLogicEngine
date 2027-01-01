import ctypes
import json
from pathlib import Path
from statistics import fmean, quantiles
import sys
from time import perf_counter

from backend.dsqp import DSQPOrchestrator


def _rss_bytes() -> dict[str, int]:
    """Return current and peak resident set size (RSS) in bytes."""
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


def _summarize_ms(samples_ms: list[float]) -> dict[str, float | int]:
    if not samples_ms:
        return {
            "n": 0,
            "min": 0.0,
            "p50": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "max": 0.0,
            "mean": 0.0,
        }
    if len(samples_ms) == 1:
        val = round(samples_ms[0], 3)
        return {
            "n": 1,
            "min": val,
            "p50": val,
            "p95": val,
            "p99": val,
            "max": val,
            "mean": val,
        }
    points = quantiles(samples_ms, n=100, method="inclusive")
    return {
        "n": len(samples_ms),
        "min": round(min(samples_ms), 3),
        "p50": round(points[49], 3),
        "p95": round(points[94], 3),
        "p99": round(points[98], 3),
        "max": round(max(samples_ms), 3),
        "mean": round(fmean(samples_ms), 3),
    }


ADVERSARIAL_QUESTIONS = [
    "Assess hidden compliance risk in a healthcare AI triage workflow.",
    "Review a financial model deployment with public reputation exposure.",
    "Find security and audit gaps in a cloud connector rollout.",
    "Evaluate legal risk when evidence sources contradict each other.",
    "Analyze schedule risk for a regulated data migration.",
    "Review AI output that may include private user information.",
    "Assess whether a policy bypass should be escalated.",
    "Evaluate a high-risk automation with uncertain provenance.",
    "Review safety controls for a customer-facing AI assistant.",
    "Analyze a knowledge graph update with weak validation.",
    "Assess a budget-sensitive production rollback plan.",
    "Review domain expert coverage for a regulatory workflow.",
    "Evaluate a proposed connector that may leak secrets.",
    "Assess whether an AI claim needs human review.",
    "Review auditability of a multi-provider LLM request.",
    "Analyze risks in an offline desktop reasoning workflow.",
    "Evaluate whether persona evidence is sufficient.",
    "Review conflicting healthcare, legal, and compliance constraints.",
]


def test_dsqp_benchmark_meets_phase_d_threshold():
    orchestrator = DSQPOrchestrator(timeout_seconds=5)
    scores = []
    latencies_ms = []
    rss_before = _rss_bytes()
    for question in ADVERSARIAL_QUESTIONS:
        started = perf_counter()
        result = orchestrator.construct_all_sync(
            question,
            {"active_axes": [8, 9, 10, 11]},
            active_axes=[8, 9, 10, 11],
            context={"query": question, "risk_domain": "high_risk"},
        )
        latencies_ms.append((perf_counter() - started) * 1000.0)
        profile_scores = [
            profile["validation"]["coverage_score"]
            for profile in result["profiles"].values()
        ]
        scores.append(sum(profile_scores) / len(profile_scores))
    rss_after = _rss_bytes()

    latency_summary = _summarize_ms(latencies_ms)
    score = round((sum(scores) / len(scores)) * 100, 2)
    report = {
        "benchmark": "DSQP deterministic offline coverage",
        "question_count": len(ADVERSARIAL_QUESTIONS),
        "score": score,
        "threshold": 95.3,
        "scores": scores,
        "layer_scope": "L4 (DSQP persona construction)",
        "latency_ms": latency_summary,
        "rss_bytes": {
            "before": rss_before["current"],
            "after": rss_after["current"],
            "delta": rss_after["current"] - rss_before["current"],
            "peak": max(rss_before["peak"], rss_after["peak"]),
        },
        "sql_query_count": 0,
    }
    report_path = Path("reports/dsqp_benchmark.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    assert score >= 95.3
    assert len(latencies_ms) == len(ADVERSARIAL_QUESTIONS)
    assert latency_summary["p99"] >= latency_summary["p95"] >= latency_summary["p50"]
    assert rss_before["current"] > 0
    assert rss_after["current"] > 0

    baseline_path = Path(__file__).with_name("perf_baseline.json")
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    dsqp_limits = baseline["dsqp_benchmark"]["thresholds_ms"]
    assert score >= baseline["dsqp_benchmark"]["min_score"]
    for percentile in ("p50", "p95", "p99"):
        assert latency_summary[percentile] <= dsqp_limits[percentile], (
            f"DSQP {percentile} regression: "
            f"{latency_summary[percentile]}ms > {dsqp_limits[percentile]}ms"
        )
