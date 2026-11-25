"""Counterbalanced grading time savings (Delta T + bootstrap CI) & pipeline latency metrics."""
from __future__ import annotations

from typing import Any, Sequence
import numpy as np


def compute_time_savings(
    pairs_sec: Sequence[tuple[float, float]],
    *,
    seed: int = 20261125,
    n_bootstrap: int = 5000,
) -> dict[str, Any]:
    """Analyze paired (manual_sec, seap_assisted_sec) grading duration measurements."""
    if not pairs_sec:
        return {
            "count": 0,
            "mean_manual_sec": None,
            "mean_seap_sec": None,
            "mean_delta_sec": None,
            "median_delta_sec": None,
            "iqr_delta_sec": None,
            "savings_percent": None,
            "bootstrap_95ci_delta_sec": None,
        }

    manual = np.array([float(m) for m, _ in pairs_sec], dtype=np.float64)
    seap = np.array([float(s) for _, s in pairs_sec], dtype=np.float64)
    if np.any(manual <= 0) or np.any(seap <= 0):
        raise ValueError("All timing observations must be positive")
    delta = manual - seap

    rng = np.random.default_rng(seed)
    boot_means = np.empty(n_bootstrap, dtype=np.float64)
    n = len(delta)
    for idx in range(n_bootstrap):
        sample_idx = rng.integers(0, n, size=n)
        boot_means[idx] = float(np.mean(delta[sample_idx]))
    ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5])
    q25, q75 = np.percentile(delta, [25.0, 75.0])
    mean_manual = float(np.mean(manual))
    mean_delta = float(np.mean(delta))

    return {
        "count": n,
        "mean_manual_sec": round(mean_manual, 3),
        "mean_seap_sec": round(float(np.mean(seap)), 3),
        "mean_delta_sec": round(mean_delta, 3),
        "median_delta_sec": round(float(np.median(delta)), 3),
        "iqr_delta_sec": round(float(q75 - q25), 3),
        "savings_percent": round((mean_delta / mean_manual) * 100.0, 2) if mean_manual > 0 else 0.0,
        "bootstrap_95ci_delta_sec": [round(float(ci_low), 3), round(float(ci_high), 3)],
    }


def compute_pipeline_performance(run_timings: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summarize end-to-end Real-Time Factor (RTF) and p50/p95 stage latencies."""
    if not run_timings:
        return {"count": 0, "mean_rtf": None, "p95_rtf": None, "stage_ms": {}}

    rtfs: list[float] = []
    stage_buckets: dict[str, list[float]] = {}
    for row in run_timings:
        audio_sec = float(row.get("audio_duration_sec", 0.0))
        total_sec = float(row.get("total_pipeline_sec", 0.0))
        if audio_sec > 0 and total_sec >= 0:
            rtfs.append(total_sec / audio_sec)
        for stage_name, ms_val in (row.get("stage_ms") or {}).items():
            stage_buckets.setdefault(stage_name, []).append(float(ms_val))

    stage_summary: dict[str, dict[str, float]] = {}
    for stage_name, values in sorted(stage_buckets.items()):
        arr = np.array(values, dtype=np.float64)
        stage_summary[stage_name] = {
            "mean_ms": round(float(np.mean(arr)), 2),
            "p50_ms": round(float(np.percentile(arr, 50)), 2),
            "p95_ms": round(float(np.percentile(arr, 95)), 2),
        }

    rtf_arr = np.array(rtfs, dtype=np.float64) if rtfs else None
    return {
        "count": len(run_timings),
        "mean_rtf": round(float(np.mean(rtf_arr)), 4) if rtf_arr is not None else None,
        "p95_rtf": round(float(np.percentile(rtf_arr, 95)), 4) if rtf_arr is not None else None,
        "stage_ms": stage_summary,
    }
