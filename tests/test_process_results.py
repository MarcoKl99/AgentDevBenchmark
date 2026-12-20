"""Tests for scripts/process_results.py.

The statistics come from ``scipy.stats.t``, so these tests focus on the wiring:
that ``summarize`` computes the mean, sample standard deviation and the 95%
interval correctly (cross-checked against ``scipy.stats.t.interval``), and that
the CLI reads the per-run files and writes the expected ``metrics_processed.json``.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from scipy import stats

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import process_results as pr  # noqa: E402


def test_summarize_matches_scipy_interval():
    values = [92.0, 77.0, 88.0, 70.0, 81.0]
    n = len(values)
    s = pr.summarize(values)
    lo, hi = stats.t.interval(0.95, n - 1, loc=sum(values) / n,
                              scale=stats.tstd(values) / math.sqrt(n))
    assert abs(s["mean"] - sum(values) / n) < 1e-12
    assert abs(s["std"] - stats.tstd(values)) < 1e-12
    assert abs(s["ci_low"] - lo) < 1e-12
    assert abs(s["ci_high"] - hi) < 1e-12
    assert abs(s["half_range"] - (hi - lo) / 2) < 1e-12
    assert abs(s["t_critical"] - stats.t.ppf(0.975, n - 1)) < 1e-12


def test_summarize_reports_median():
    # The median is robust to outliers: one extreme value does not move it.
    assert pr.summarize([10.0, 20.0, 30.0])["median"] == 20.0
    assert pr.summarize([10.0, 20.0, 30.0, 40.0])["median"] == 25.0
    assert pr.summarize([0.0, 90.0, 95.0, 96.0])["median"] == 92.5
    assert pr.summarize([7.0])["median"] == 7.0
    assert pr.summarize([])["median"] is None


def test_bootstrap_median_ci_brackets_the_median():
    values = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0]
    low, high = pr.bootstrap_median_ci(values)
    assert low <= pr.summarize(values)["median"] <= high
    assert low < high


def test_bootstrap_median_ci_is_reproducible():
    values = [88.0, 92.0, 95.0, 99.0, 0.0, 93.0]
    assert pr.bootstrap_median_ci(values) == pr.bootstrap_median_ci(values)


def test_bootstrap_median_ci_is_robust_to_an_outlier():
    # A single extreme value barely moves the median: the interval stays near the
    # bulk of the data, far from the 0 outlier.
    base = [88.0, 90.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0]
    low, high = pr.bootstrap_median_ci(base + [0.0])
    assert low > 85.0
    assert high < 100.0


def test_bootstrap_median_ci_needs_two_samples():
    assert pr.bootstrap_median_ci([]) == (None, None)
    assert pr.bootstrap_median_ci([5.0]) == (None, None)


def test_summarize_two_samples():
    # Two samples (92.0, 77.0): mean 84.5, sample sd sqrt(112.5).
    s = pr.summarize([92.0, 77.0])
    assert s["n"] == 2
    assert abs(s["mean"] - 84.5) < 1e-9
    assert abs(s["std"] - math.sqrt(112.5)) < 1e-9
    assert abs(s["t_critical"] - 12.706204736174696) < 1e-9
    assert abs(s["half_range"] - 95.29653552131022) < 1e-6
    assert abs(s["ci_low"] - (-10.796535521310218)) < 1e-6
    assert abs(s["ci_high"] - 179.79653552131022) < 1e-6


def test_summarize_half_range_equals_half_width():
    for values in ([1.0, 2.0, 4.0], [10.0, 12.0], [3.0, 3.0, 3.0, 3.0]):
        s = pr.summarize(values)
        assert abs(s["half_range"] - (s["ci_high"] - s["ci_low"]) / 2) < 1e-12


def test_summarize_insufficient_samples():
    assert pr.summarize([])["mean"] is None
    assert pr.summarize([])["median_ci_low"] is None
    one = pr.summarize([5.0])
    assert one["n"] == 1 and one["mean"] == 5.0
    for key in ("std", "t_critical", "half_range", "ci_low", "ci_high",
                "median_ci_low", "median_ci_high"):
        assert one[key] is None


def test_summarize_constant_values_have_zero_width():
    s = pr.summarize([4.0, 4.0, 4.0])
    assert s["std"] == 0.0
    assert s["half_range"] == 0.0
    assert s["ci_low"] == s["ci_high"] == 4.0


def test_run_throughput_from_trace(tmp_path):
    # 60 output + 40 reasoning tokens over a 2 s step -> 50 tokens/second.
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    (run_dir / "implementer.jsonl").write_text(
        json.dumps({"ts": 1000, "type": "step_start"}) + "\n"
        + json.dumps({"ts": 3000, "type": "step_finish",
                      "tokens": {"input": 100, "output": 60, "reasoning": 40}}) + "\n"
    )
    assert pr.run_throughput(run_dir) == 50.0


def test_run_throughput_without_trace(tmp_path):
    assert pr.run_throughput(tmp_path) is None


def test_run_throughput_ignores_tool_time(tmp_path):
    # The tool's own timing is ignored (it is unreliable across providers): a
    # generation-bound step counts its full duration.
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    (run_dir / "implementer.jsonl").write_text(
        json.dumps({"ts": 1000, "type": "step_start"}) + "\n"
        + json.dumps({"ts": 2500, "type": "tool", "tool": "edit",
                      "time": {"start": 1000, "end": 4000}}) + "\n"
        + json.dumps({"ts": 5000, "type": "step_finish",
                      "tokens": {"input": 10, "output": 100}}) + "\n"
    )
    # 100 tokens over the full 4 s step -> 25 tokens/second.
    assert pr.run_throughput(run_dir) == 25.0


def test_run_throughput_skips_slow_tool_steps(tmp_path):
    # A step that runs a command is excluded (its duration is mostly tool time);
    # the generation-bound edit step counts, 350 tokens over 6 s.
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    (run_dir / "implementer.jsonl").write_text(
        json.dumps({"ts": 0, "type": "step_start"}) + "\n"
        + json.dumps({"ts": 500, "type": "tool", "tool": "shell"}) + "\n"
        + json.dumps({"ts": 17000, "type": "step_finish", "tokens": {"output": 67}}) + "\n"
        + json.dumps({"ts": 17000, "type": "step_start"}) + "\n"
        + json.dumps({"ts": 17500, "type": "tool", "tool": "edit"}) + "\n"
        + json.dumps({"ts": 23000, "type": "step_finish", "tokens": {"output": 350}}) + "\n"
    )
    assert abs(pr.run_throughput(run_dir) - 350 / 6) < 1e-9


def test_cli_end_to_end(tmp_path):
    model_dir = tmp_path / "mymodel"
    for run, score, secs, cost, steps in [(1, 92.0, 629, 0.0, 7), (2, 77.0, 945, 0.0, 11)]:
        run_dir = model_dir / f"run-{run}"
        run_dir.mkdir(parents=True)
        (run_dir / "metrics.json").write_text(json.dumps({
            "run": run, "judge_score": score,
            "implement_seconds": secs, "implement_cost_usd": cost,
            "implement_steps": steps, "implement_tool_calls": steps * 2,
        }))

    assert pr.main(["process_results.py", str(model_dir)]) == 0

    out = json.loads((model_dir / "metrics_processed.json").read_text())
    assert out["model_id"] == "mymodel"
    assert out["samples"] == 2
    assert out["confidence_level"] == 0.95
    assert set(out["metrics"]) == {
        "judge_score", "implement_seconds", "implement_cost_usd",
        "implement_steps", "implement_tool_calls", "implement_tokens_per_second",
        "implement_attempts", "implement_peak_ram_mb",
    }
    assert out["metrics"]["implement_steps"]["mean"] == 9.0
    assert out["metrics"]["implement_tool_calls"]["mean"] == 18.0
    js = out["metrics"]["judge_score"]
    assert js["n"] == 2
    assert js["mean"] == 84.5
    assert js["median"] == 84.5
    assert js["median_ci_low"] <= js["median"] <= js["median_ci_high"]


def test_cli_rejects_missing_runs(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert pr.main(["process_results.py", str(empty)]) == 1
