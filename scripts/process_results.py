#!/usr/bin/env python3
"""Aggregate per-run benchmark metrics into 95% confidence intervals.

Reads ``results/<model-id>/run-*/metrics.json``, extracts the judge score and
the implementer's time, cost, step count, tool-call count, attempt count, peak
RAM and generation throughput (derived from the trace), and writes the mean, the
median (robust to outliers) and a 95% confidence interval for each to
``results/<model-id>/metrics_processed.json``.

Usage:
    .venv/bin/python scripts/process_results.py <model-results-dir>

Example:
    .venv/bin/python scripts/process_results.py \
        01-catalog-api/results/qwen4:35b-a3b-nvfp4

The mean's interval uses the Student's t distribution with ``n - 1`` degrees of
freedom (``scipy.stats.t``), which is the small-sample correct choice. The
median's interval is a percentile bootstrap, because the median has no
closed-form interval and the bootstrap makes no normality assumption (which
matters for a bimodal sample, e.g. one run that scored 0). Both need at least two
runs.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median, stdev

from scipy import stats

CONFIDENCE = 0.95
METRICS = ("judge_score", "implement_seconds", "implement_cost_usd",
           "implement_steps", "implement_tool_calls", "implement_tokens_per_second",
           "implement_attempts", "implement_peak_ram_mb")
RUN_RE = re.compile(r"run-(\d+)$")

# The median has no closed-form interval, so it gets a percentile bootstrap.
# A fixed seed keeps the output reproducible.
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 42


def bootstrap_median_ci(
    values: list[float],
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    confidence: float = CONFIDENCE,
) -> tuple[float | None, float | None]:
    """Percentile bootstrap confidence interval for the median.

    The median has no closed-form interval, so resample the values with
    replacement, take the median of each resample, and read the empirical
    percentiles. Unlike the Student's *t* interval this assumes nothing about the
    distribution, which matters for a bimodal sample (e.g. a single 0-score run).
    Returns ``(None, None)`` when there are fewer than two samples.
    """
    n = len(values)
    if n < 2:
        return None, None
    rng = random.Random(seed)
    medians = sorted(
        median([values[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples)
    )
    alpha = (1.0 - confidence) / 2.0
    low = medians[int(alpha * resamples)]
    high = medians[min(resamples - 1, int((1.0 - alpha) * resamples))]
    return low, high


def summarize(values: list[float]) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "median_ci_low": None,
                "median_ci_high": None, "std": None, "t_critical": None,
                "half_range": None, "ci_low": None, "ci_high": None}
    m = mean(values)
    med = median(values)
    med_low, med_high = bootstrap_median_ci(values)
    if n == 1:
        # A confidence interval needs at least two samples.
        return {"n": 1, "mean": m, "median": med, "median_ci_low": med_low,
                "median_ci_high": med_high, "std": None, "t_critical": None,
                "half_range": None, "ci_low": None, "ci_high": None}
    s = stdev(values)  # sample standard deviation (n - 1 denominator)
    t_critical = stats.t.ppf(1.0 - (1.0 - CONFIDENCE) / 2.0, n - 1)
    half_range = t_critical * s / math.sqrt(n)
    return {"n": n, "mean": m, "median": med, "median_ci_low": med_low,
            "median_ci_high": med_high, "std": s, "t_critical": t_critical,
            "half_range": half_range, "ci_low": m - half_range, "ci_high": m + half_range}


# Tools that run arbitrary commands and can dominate a step's wall time.
SLOW_TOOLS = frozenset({"shell", "execute", "bash"})


def run_throughput(run_dir: Path) -> float | None:
    """Generation throughput for one run, in tokens per second.

    Sums the tokens the model generated (output + reasoning) over the
    generation-bound steps — those whose tool does not run an arbitrary command
    — and divides by their duration. Steps that run a command (``shell`` /
    ``execute`` / ``bash``) are excluded: a step spans both the model call and
    the tool it invokes, so such a step's duration is mostly tool time, not
    generation. The tool's own ``time`` is deliberately not used to correct
    this: it is reported inconsistently across providers (it can start before
    the model has finished streaming). Returns ``None`` when the trace is
    missing or has no generation-bound step.
    """
    try:
        lines = (run_dir / "implementer.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None

    tokens = 0
    seconds = 0.0
    start = None
    slow = False
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "step_start":
            start = event.get("ts")
            slow = False
        elif kind == "tool" and start is not None:
            if event.get("tool") in SLOW_TOOLS:
                slow = True
        elif kind == "step_finish" and start is not None:
            counts = event.get("tokens") or {}
            generated = counts.get("output", 0) + counts.get("reasoning", 0)
            duration = (event.get("ts", start) - start) / 1000.0
            if duration > 0.5 and not slow:
                tokens += generated
                seconds += duration
            start = None
    return tokens / seconds if seconds > 0 else None


def load_runs(model_dir: Path) -> list[dict]:
    run_dirs = sorted(
        (p for p in model_dir.iterdir() if p.is_dir() and RUN_RE.match(p.name)),
        key=lambda p: int(RUN_RE.match(p.name).group(1)),
    )
    runs = []
    for run_dir in run_dirs:
        metrics_file = run_dir / "metrics.json"
        if metrics_file.is_file():
            run = json.loads(metrics_file.read_text(encoding="utf-8"))
            run.setdefault("implement_tokens_per_second", run_throughput(run_dir))
            runs.append(run)
    return runs


def round_or_none(value, digits: int = 6):
    return None if value is None else round(value, digits)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: process_results.py <model-results-dir>", file=sys.stderr)
        return 2

    model_dir = Path(argv[1])
    if not model_dir.is_dir():
        print(f"error: not a directory: {model_dir}", file=sys.stderr)
        return 2

    runs = load_runs(model_dir)
    if not runs:
        print(f"error: no run-*/metrics.json found under {model_dir}", file=sys.stderr)
        return 1

    metrics = {}
    for name in METRICS:
        values = [float(r[name]) for r in runs if isinstance(r.get(name), (int, float))]
        summary = summarize(values)
        metrics[name] = {key: round_or_none(summary[key]) for key in
                         ("n", "mean", "median", "median_ci_low", "median_ci_high",
                          "std", "t_critical", "half_range", "ci_low", "ci_high")}

    result = {
        "model_id": model_dir.name,
        "samples": len(runs),
        "confidence_level": CONFIDENCE,
        "method": "student-t",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "metrics": metrics,
    }

    out_path = model_dir / "metrics_processed.json"
    out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    print(f"wrote {out_path}  ({len(runs)} samples)")
    for name, m in metrics.items():
        if m["ci_low"] is None:
            print(f"  {name}: n={m['n']} mean={m['mean']} median={m['median']}"
                  f" (not enough samples for a CI)")
        else:
            print(f"  {name}: n={m['n']} mean={m['mean']} ± {m['half_range']}"
                  f"  95% CI=[{m['ci_low']}, {m['ci_high']}]"
                  f"  | median={m['median']} [{m['median_ci_low']}, {m['median_ci_high']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
