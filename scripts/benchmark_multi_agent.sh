#!/usr/bin/env bash
#
# Benchmark one task with the static multi-agent implementer configuration:
# multiple agents with predefined roles and responsibilities (Planner,
# Developer, Tester, Reviewer), followed by the unchanged independent judge
# panel. Same CLI interface as scripts/benchmark.sh.
#
# Usage:
#   scripts/benchmark_multi_agent.sh [-n runs] <task-directory> <implement-model>...
#
# Example (single model):
#   scripts/benchmark_multi_agent.sh -n 5 01-catalog-api/task \
#     "deepinfra/Qwen/Qwen4-Max#high"
#
# Example (batch, e.g. overnight):
#   scripts/benchmark_multi_agent.sh -n 5 01-catalog-api/task \
#     "deepinfra/Qwen/Qwen3.5-397B-A17B" \
#     "deepinfra/Qwen/Qwen3.8-Max" \
#     "deepinfra/Qwen/Qwen4-Max#high"
#
# -n runs (default 1) repeats the full implement + judge cycle that many times
# per model. Runs already on disk
# (results-multi-agent/<model-id>/<run-id>/metrics.json) are skipped, so raising
# -n resumes and only the missing runs are executed.
#
# The implementer stage runs the static multi-agent orchestrator agent
# (`.opencode/multi-agent/agents/orchestrator.md`), which delegates to the
# planner, developer, tester and reviewer subagents. The agent definitions are
# copied into the implementer's read-only `.opencode` overlay; every subagent
# inherits the model passed on the command line (no `model:` is configured on
# them). The fixed implementer prompt is unchanged, and the implementer stage
# keeps its `implementer` trace/metrics names.
#
# The judge panel, its prompt, the database/task resets, retries, timeouts and
# the score aggregation are identical to scripts/benchmark.sh; each judge still
# gets only its own `judge.md` overlay.
#
# Isolation is identical to scripts/benchmark.sh: the container mounts only the
# task directory at /workspace plus the read-only stage `.opencode` overlay and
# config; credentials pass only via `docker --env-file`; web search is disabled;
# the host's OpenCode data directory is never mounted.
#
# Results are written to a separate tree so they never mix with single-agent
# runs:
#   <task-parent>/results-multi-agent/<model-id>/<run-id>/
# with the same layout and schema-compatible metrics.json (JUDGE-<n>.md,
# implementer.jsonl, judge-<n>.jsonl, attempts.log, implementer.failure.log on
# failure).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

# Configure the static multi-agent implementer and delegate to the shared
# harness. All values are overridable from the environment, like the knobs
# documented in scripts/benchmark.sh.
export IMPLEMENT_AGENT="${IMPLEMENT_AGENT:-orchestrator}"
export IMPLEMENT_OVERLAY_DIR="${IMPLEMENT_OVERLAY_DIR:-$REPO_ROOT/.opencode/multi-agent}"
export RESULTS_NAME="${RESULTS_NAME:-results-multi-agent}"
export PROGRAM_NAME="${PROGRAM_NAME:-benchmark_multi_agent.sh}"

exec "$REPO_ROOT/scripts/benchmark.sh" "$@"
