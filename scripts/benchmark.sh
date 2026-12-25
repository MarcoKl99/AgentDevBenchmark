#!/usr/bin/env bash
#
# Benchmark one task: run the implementer, then an independent judge.
#
# Usage:
#   scripts/benchmark.sh [-n runs] <task-directory> <implement-model>...
#
# Example (single model):
#   scripts/benchmark.sh -n 5 01-catalog-api/task \
#     "deepinfra/Qwen/Qwen4-Max#high"
#
# Example (batch, e.g. overnight):
#   scripts/benchmark.sh -n 5 01-catalog-api/task \
#     "deepinfra/Qwen/Qwen3.5-397B-A17B" \
#     "deepinfra/Qwen/Qwen3.8-Max" \
#     "deepinfra/Qwen/Qwen4-Max#high" \
#     "ollama/qwen3.5:35b-a3b-mlx-bf16" \
#     "ollama/qwen3.8:27b-mlx-bf16" \
#     "ollama/qwen4:35b-a3b-mlx-bf16"
#
# -n runs (default 1) repeats the full implement + judge cycle that many times
# per model. Runs already on disk
# (<task-parent>/<results-name>/<model-id>/<run-id>/metrics.json) are
# skipped, so raising -n resumes and only the missing runs are executed.
#
# Each model is processed in turn and each run is isolated: a failing run is
# logged and the batch moves on to the next run/model. The script exits non-zero
# if any run failed, so a night's worth of failures is not silently ignored.
#
# A model's #variant names a reasoning-effort level from its catalog metadata and
# is NOT uniform across models: an unsupported level fails with
# "provider.no-route Variant unavailable". DeepInfra models expose low/high/max
# and Claude models low/medium/high/xhigh/max.
#
# The implementer step is retried on failure (default 4 attempts, 10s apart) to
# absorb transient errors such as a local Ollama model briefly not being found.
# Every attempt and its duration are recorded (attempts.log and the run's
# metrics), so retry overhead is visible; on failure the tail of the raw stream
# is kept as <stage>.failure.log. Override the retries with the
# IMPLEMENT_ATTEMPTS / IMPLEMENT_RETRY_DELAY environment variables.
#
# Each judge in the panel (default: GLM-5.3 and DeepSeek-V4.1-Flash-1214)
# runs as its own
# independent OpenCode session in the task directory, so a judge never sees the
# implementation transcript, and the judges' scores are aggregated.
#
# Isolation:
# - The agent runs inside the docker/agent image with only the task directory
#   mounted, so the repository (init-states/) is not reachable at all. Ollama and
#   PostgreSQL stay on the host and are reached via host.docker.internal.
# - The host's OpenCode data directory (its SQLite DB, which holds credentials
#   and every session) is never mounted. Credentials are passed to the container
#   with `docker --env-file .env` (or the ambient environment when no file
#   exists), and each stage gets its own private, ephemeral data directory.
#
# After each run, the metrics are written to
#   <task-parent>/<results-name>/<model-id>/<run-id>/metrics.json
# and the judge verdict is moved to
#   <task-parent>/<results-name>/<model-id>/<run-id>/JUDGE-<n>.md
# where <results-name> is RESULTS_NAME (default `results`; the multi-agent
# script uses `results-multi-agent`).
#
# The full event trace of each stage is kept alongside, one file per stage:
#   <task-parent>/<results-name>/<model-id>/<run-id>/implementer.jsonl
#   <task-parent>/<results-name>/<model-id>/<run-id>/judge-<n>.jsonl
# along with the implementer's attempts (attempts.log) and, when a stage fails,
# the tail of its raw stream (<stage>.failure.log). Render a readable transcript
# with scripts/render_stream.py.
#
# The task directory is reset to the challenge's initial state before every run
# (wiped completely and repopulated from init-states/<challenge>/) and emptied
# again after every run, so agent-generated code never lingers in task/* and
# cannot be committed accidentally.
#
# The judge command is selected per challenge:
#   .opencode/commands/judge-<challenge>.md
#
# Implementer / output configuration (all default to the single-agent setup and
# can be overridden with environment variables; scripts/benchmark_multi_agent.sh
# uses them to run the static multi-agent implementer):
# - IMPLEMENT_AGENT: OpenCode agent ID the implementer stage runs (default
#   `build`, the built-in coding agent).
# - IMPLEMENT_OVERLAY_DIR: directory copied into the implementer's read-only
#   `.opencode` overlay before the run (default empty, so the implementer gets no
#   agent definitions). The multi-agent script points it at its role agents.
# - RESULTS_NAME: results directory name under the task's parent (default
#   `results`); the multi-agent script uses `results-multi-agent` to keep its
#   results separate.
# - PROGRAM_NAME: program name shown in usage messages (default `benchmark.sh`).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# Independent judge panel: each judge evaluates the same project in its own
# session. Their scores are aggregated (mean) and reported individually.
# Comma-separated; override with the JUDGE_MODELS environment variable.
JUDGE_MODELS_STR="${JUDGE_MODELS:-deepinfra/zai-org/GLM-5.3#high,deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1214#high}"
IFS=',' read -r -a JUDGE_MODELS <<< "$JUDGE_MODELS_STR"
INIT_STATES_DIR="$REPO_ROOT/init-states"

# Credentials file passed to the container with `docker --env-file` (plain
# `KEY=value` lines). Git-ignored; see .env.example. Override with ENV_FILE.
ENV_FILE="${ENV_FILE:-$REPO_ROOT/.env}"

# Implementer agent ID, optional implementer overlay source directory, results
# directory name and usage program name (see the header comments).
IMPLEMENT_AGENT="${IMPLEMENT_AGENT:-build}"
IMPLEMENT_OVERLAY_DIR="${IMPLEMENT_OVERLAY_DIR:-}"
RESULTS_NAME="${RESULTS_NAME:-results}"
PROGRAM_NAME="${PROGRAM_NAME:-benchmark.sh}"

# Fixed session title for every stage. Setting it stops OpenCode from generating
# one: that generation runs after the agent's turn and can fail the whole run
# when the model is momentarily busy, even though the work is done.
SESSION_TITLE="agentic-coding-benchmark"

# Wall-clock limit for a single stage, in seconds. A stage that hangs — e.g. an
# agent that leaves a background server running, which makes OpenCode wait
# forever — is killed so an unattended batch cannot stall. The salvage check
# below still keeps the work when the stage had already finished its turn.
# Override with STAGE_TIMEOUT; set 0 to disable.
STAGE_TIMEOUT="${STAGE_TIMEOUT:-7200}"

# Grace, in seconds, after OpenCode reports it is waiting on a background job
# (`background_wait`) before the container is stopped. It gives a short-lived
# background job time to finish; a server that never exits is stopped, so the
# stage ends instead of hanging. A wait whose pending jobs are all subagents
# (`kind: "subagent"`, normal for the multi-agent workflow, where subagents
# always run in the background) is not a hang and is left to finish.
# Override with BACKGROUND_GRACE.
BACKGROUND_GRACE="${BACKGROUND_GRACE:-10}"

# Database connection passed to the agent container, and the container that runs
# the provided PostgreSQL. reset_db recreates it from scratch before every run so
# each run sees the pristine seed data. Override with the DB_* environment
# variables.
DB_PORT="${DB_PORT:-5432}"
DB_NAME="${DB_NAME:-ecommerce_db}"
DB_USER="${DB_USER:-benchmark}"
DB_PASSWORD="${DB_PASSWORD:-benchmark}"
DB_CONTAINER="${DB_CONTAINER:-ecommerce_postgres}"

# Directory of the run currently being executed
# (<results-name>/<model-id>/run-N). Set by execute_run; the per-stage event
# traces are written here.
RUN_DIR=""

# Populated by run_implementer: how many attempts it needed and how long each
# took (seconds, space-separated). Recorded in the run's metrics.json.
IMPLEMENT_ATTEMPTS_USED=0
IMPLEMENT_ATTEMPT_SECONDS=""

# The agent always runs inside a container that only sees the task directory
# (the repository is not reachable at all); it needs the docker/agent image
# built (`docker build -t opencode-bench:latest docker/agent`).
CONTAINER_IMAGE="${CONTAINER_IMAGE:-opencode-bench:latest}"

# The implementer is retried on failure to absorb transient issues such as a
# local Ollama model briefly not being found right after it is requested.
IMPLEMENT_ATTEMPTS="${IMPLEMENT_ATTEMPTS:-4}"
IMPLEMENT_RETRY_DELAY="${IMPLEMENT_RETRY_DELAY:-1}"

fmt_duration() {
  printf '%02d:%02d:%02d' $(($1 / 3600)) $((($1 % 3600) / 60)) $(($1 % 60))
}

# System memory in use, in MB: active + wired + compressed pages from vm_stat.
# A cheap, allocation-free proxy for how much of the machine is occupied.
# vm_stat is macOS-only; elsewhere the read yields nothing and the sampler
# records 0. The trailing `|| true` keeps the pipeline from failing the caller
# under `set -o pipefail` when the command is absent.
system_used_mb() {
  vm_stat 2>/dev/null | awk '
    /Pages active/                 {a=$3}
    /Pages wired down/             {w=$4}
    /Pages occupied by compressor/ {c=$5}
    END {printf "%d", (a+w+c)*16384/1048576}' || true
}

# Track peak system memory (MB) in the background until the stop file appears,
# writing the running peak to <out>. This records a run's memory footprint — the
# axis that decides whether a model fits beside the developer's own stack.
ram_sampler() {
  local out="$1" stop="$2" peak=0 used
  local parent=$PPID
  # Stop when told to, or if the parent shell goes away (so it can never leak).
  while kill -0 "$parent" 2>/dev/null; do
    used="$(system_used_mb)"
    if [[ "$used" =~ ^[0-9]+$ ]] && (( used > peak )); then
      peak="$used"
      printf '%s\n' "$peak" > "$out"
    fi
    [[ -e "$stop" ]] && break
    sleep 2
  done
}

# True when a provider credential is available to the container: either in the
# env file or exported in the environment (the fallback when there is no file).
has_credential() {
  local name="$1"
  [[ -n "${!name:-}" ]] && return 0
  [[ -f "$ENV_FILE" ]] && grep -qE "^[[:space:]]*${name}=" "$ENV_FILE"
}

# True when a stage's condensed trace ends with a completed turn: the last
# step_finish has reason "stop", and the session is not still waiting on a
# subagent. OpenCode can exit non-zero on a provider error *after* that point (a
# post-completion request such as the session title), even though the agent
# already finished its work. A trace that ends in a `background_wait` on
# subagent jobs, however, was cut off while the subagents were still working
# and must not be salvaged as complete.
stage_completed() {
  local trace="$1"
  [[ -f "$trace" ]] || return 1
  python3 - "$trace" <<'PY'
import json
import sys

last = None
waiting_subagent = False
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except ValueError:
        continue
    etype = event.get("type")
    if etype == "background_wait":
        jobs = event.get("jobs")
        waiting_subagent = bool(
            isinstance(jobs, list) and jobs
            and any(isinstance(job, dict) and job.get("kind") == "subagent" for job in jobs)
        )
    elif etype in ("step_start", "step_finish", "message", "tool", "reasoning"):
        waiting_subagent = False
        if etype == "step_finish":
            last = event.get("reason")
sys.exit(0 if last == "stop" and not waiting_subagent else 1)
PY
}

# Cost of the most recent agent run, summed from the captured JSON stream.
OC_COST=""
last_cost() {
  printf '%s' "${OC_COST:-0}"
}

# <model-id>: last segment of the model string, without the #variant suffix,
# with any character unsafe for a directory name replaced by "-".
model_id() {
  printf '%s' "${1##*/}" | sed -E 's/#.*$//; s/[^A-Za-z0-9._:-]+/-/g'
}

# Remove everything inside the task directory (including hidden files such as
# .env, .venv and caches), leaving it empty.
clear_task_dir() {
  find "$TASK_DIR_ABS" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
}

# Reset the task directory to the challenge's initial state: clear it, then copy
# the pristine tree from init-states/<challenge>.
reset_task_dir() {
  local init_dir="$INIT_STATES_DIR/$CHALLENGE"
  if [[ ! -d "$init_dir" ]]; then
    echo "error: no init state for challenge '$CHALLENGE' ($init_dir)" >&2
    return 1
  fi
  clear_task_dir
  cp -a "$init_dir/." "$TASK_DIR_ABS/"
}

# Recreate the challenge's database before every run: tear down the container and
# its volume, then start it again so the init SQL seeds a pristine database. This
# also restarts the container if it went missing. No-op when the challenge has no
# infrastructure.
reset_db() {
  local compose="$REPO_ROOT/$CHALLENGE/infrastructure/docker-compose.yaml"
  [[ -f "$compose" ]] || return 0
  docker compose -f "$compose" down -v --remove-orphans >/dev/null 2>&1 || true
  docker compose -f "$compose" up -d >/dev/null 2>&1 || true
  local attempt
  for (( attempt = 1; attempt <= 30; attempt++ )); do
    if docker ps --format '{{.Names}} {{.Status}}' 2>/dev/null | grep -q "${DB_CONTAINER}.*healthy"; then
      return 0
    fi
    sleep 2
  done
  echo "warning: database container '$DB_CONTAINER' did not become healthy" >&2
  return 0
}

# True when the latest `background_wait` event in the raw stream is a genuine
# hang: its pending jobs include a non-subagent job (e.g. a leftover dev server
# with kind "shell") or there are no jobs at all. In OpenCode V2 subagents
# always run in the background and the parent waits on them with kind
# "subagent"; that is normal work, not a hang, so the watcher keeps waiting
# (STAGE_TIMEOUT bounds a hung subagent). Candidate lines are piped to python on
# stdin (not argv) and parsed newest-first, requiring a real top-level
# `background_wait` event, so a tool output that merely echoes the string is
# never mistaken for a wait.
background_wait_is_hang() {
  local raw="$1"
  grep -a -F 'background_wait' "$raw" 2>/dev/null | tail -n 50 |
    python3 -c '
import json
import sys

def is_subagent(job):
    return isinstance(job, dict) and job.get("kind") == "subagent"

for line in reversed(sys.stdin.read().splitlines()):
    line = line.strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except ValueError:
        continue
    if not isinstance(event, dict) or event.get("type") != "background_wait":
        continue
    jobs = event.get("jobs")
    if not isinstance(jobs, list) or not jobs or not all(is_subagent(job) for job in jobs):
        sys.exit(0)  # genuine hang: non-subagent job or no jobs
    sys.exit(1)  # waiting on subagents: keep waiting
sys.exit(1)  # no real background_wait event: not a hang
'
}

# Run the agent under the configured isolation. The first argument is the stage
# (implementer|judge) and selects which project `.opencode` overlay is mounted
# into the container: the implementer gets its configured agent overlay (empty
# by default, so it uses the built-in `build` agent; or a copy of
# IMPLEMENT_OVERLAY_DIR), the judge gets only its own agent definition. Neither
# stage can read the other's instructions, and the prompt itself is always
# passed as the message argument rather than mounted.
# - container: only the task directory (plus a read-only stage overlay and
#   config) is mounted; the repository is invisible. Credentials come from the
#   env file (`docker --env-file`) rather than the host's data directory, so the
#   host's OpenCode database is never shared. The agent reaches the host's
#   Ollama/PostgreSQL via host.docker.internal.
#   `opencode models` warms the provider registry first, which avoids the
#   provider.no-route race for the local Ollama provider. The JSON event stream
#   is rendered as a readable transcript by scripts/render_stream.py while the
#   raw JSON is captured for the cost.
oc_run() {
  local stage="$1"; shift
  local raw rc
  # Stage-specific project overlay (created in the container setup below).
  local opencode_dir="$IMPL_OPENCODE_DIR"
  [[ "$stage" == judge* ]] && opencode_dir="$JUDGE_OPENCODE_DIR"
  # The raw stream is tee'd to a temp file for the cost sum, while
  # render_stream.py mirrors it into a condensed trace next to the run's
  # metrics (one JSON object per event, flushed as it streams so an interrupted
  # run keeps its log). The temp raw file is removed afterwards.
  raw="$(mktemp)"
  # Stream it live to the terminal; a renderer failure must not fail the run,
  # so the exit code is taken from docker (PIPESTATUS[0]).
  #
  # The host's OpenCode data directory is deliberately NOT mounted. Its SQLite
  # database holds the host's credentials but also every session, and sharing
  # it across the container boundary corrupts the DB (concurrent writers over a
  # bind mount) and would expose the host's state to the agent. Credentials
  # come from the env file (or, absent one, the ambient environment); the
  # container keeps its own private data directory, discarded with --rm, so the
  # implementer and the judge never share a database either.
  local env_args=()
  if [[ -f "$ENV_FILE" ]]; then
    env_args=(--env-file "$ENV_FILE")
  else
    env_args=(-e DEEPINFRA_API_KEY -e ANTHROPIC_API_KEY)
  fi
  # When OpenCode finishes its turn but a background job is still running — for
  # example a dev server the agent started and left up — `opencode run` blocks
  # in `background_wait` forever. A watcher stops the container once that
  # happens, so the stage ends (and its measured time stays accurate) instead
  # of hanging; the salvage check keeps the work it already finished. A
  # `background_wait` whose pending jobs are all subagents is normal in the
  # multi-agent workflow and is left to finish (STAGE_TIMEOUT bounds it).
  local container_name="opencode-bench-$$-$RANDOM"
  (
    while true; do
      if background_wait_is_hang "$raw"; then
        sleep "$BACKGROUND_GRACE"
        docker stop "$container_name" >/dev/null 2>&1
        break
      fi
      sleep 1
    done
  ) &
  local watcher_pid=$!
  if docker run --rm --name "$container_name" \
       --add-host host.docker.internal:host-gateway \
       -v "$TASK_DIR_ABS:/workspace" \
       -v "$opencode_dir:/workspace/.opencode:ro" \
       -v "$CONTAINER_CONFIG:/root/.config/opencode/opencode.json:ro" \
       -e DB_HOST=host.docker.internal \
       -e DB_PORT="$DB_PORT" \
       -e DB_NAME="$DB_NAME" \
       -e DB_USER="$DB_USER" \
       -e DB_PASSWORD="$DB_PASSWORD" \
       -e STAGE_TIMEOUT="$STAGE_TIMEOUT" \
       "${env_args[@]}" \
       -w /workspace \
       "$CONTAINER_IMAGE" \
       sh -c 'opencode models >/dev/null 2>&1; exec timeout "$STAGE_TIMEOUT" opencode run --format json "$@"' sh --title "$SESSION_TITLE" "$@" \
       2>&1 | tee "$raw" | python3 "$REPO_ROOT/scripts/render_stream.py" --label "$stage" --trace "$RUN_DIR/$stage.jsonl"; then
    rc=0
  else
    rc=${PIPESTATUS[0]}
  fi
  kill "$watcher_pid" 2>/dev/null || true
  wait "$watcher_pid" 2>/dev/null || true
  OC_COST="$(python3 - "$raw" <<'PY'
import json
import sys

total = 0.0
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except ValueError:
        continue
    part = event.get("part", {})
    if part.get("type") == "step-finish" and isinstance(part.get("cost"), (int, float)):
        total += part["cost"]
print(total)
PY
)"
  # On failure, keep the tail of the raw stream: the condensed trace may omit the
  # provider error that caused the non-zero exit, and the raw file is removed.
  if (( rc != 0 )); then
    tail -c 200000 "$raw" > "$RUN_DIR/$stage.failure.log" 2>/dev/null || true
  fi
  rm -f "$raw"
  return "$rc"
}

# Run the implementer, retrying on failure. A local (Ollama) model is
# occasionally reported as not found for a moment right after it is requested;
# retrying absorbs that transient flakiness. The task directory is reset between
# attempts so each retry starts from a clean state.
#
# Every attempt is recorded in <run-dir>/attempts.log and summarised in
# IMPLEMENT_ATTEMPTS_USED / IMPLEMENT_ATTEMPT_SECONDS, so retry overhead (a
# crashed or timed-out attempt) is visible instead of silently inflating the
# implement time.
run_implementer() {
  local model="$1"
  local attempt rc start elapsed
  IMPLEMENT_ATTEMPTS_USED=0
  IMPLEMENT_ATTEMPT_SECONDS=""
  : > "$RUN_DIR/attempts.log"
  for (( attempt = 1; attempt <= IMPLEMENT_ATTEMPTS; attempt++ )); do
    start=$SECONDS
    rc=0
    oc_run implementer --model "$model" --agent "$IMPLEMENT_AGENT" --auto \
      "$(cat "$REPO_ROOT/.opencode/commands/implement.md")" || rc=$?
    elapsed=$((SECONDS - start))
    IMPLEMENT_ATTEMPTS_USED=$attempt
    IMPLEMENT_ATTEMPT_SECONDS="${IMPLEMENT_ATTEMPT_SECONDS:+$IMPLEMENT_ATTEMPT_SECONDS }$elapsed"
    if (( rc == 0 )); then
      printf 'attempt %d: ok rc=0 %ds\n' "$attempt" "$elapsed" >> "$RUN_DIR/attempts.log"
      return 0
    fi
    # A post-completion provider error makes OpenCode exit non-zero even though
    # the implementer finished its turn. Accept the work instead of resetting and
    # paying for another full run.
    if stage_completed "$RUN_DIR/implementer.jsonl"; then
      printf 'attempt %d: completed then exited rc=%d %ds\n' "$attempt" "$rc" "$elapsed" >> "$RUN_DIR/attempts.log"
      echo "!!! implementer exited non-zero after completing; keeping its work" >&2
      return 0
    fi
    printf 'attempt %d: failed rc=%d %ds\n' "$attempt" "$rc" "$elapsed" >> "$RUN_DIR/attempts.log"
    if (( attempt < IMPLEMENT_ATTEMPTS )); then
      echo "!!! implementer attempt $attempt/$IMPLEMENT_ATTEMPTS failed for $model; resetting and retrying in ${IMPLEMENT_RETRY_DELAY}s" >&2
      sleep "$IMPLEMENT_RETRY_DELAY"
      reset_db
      reset_task_dir
    fi
  done
  echo "!!! implementer failed after $IMPLEMENT_ATTEMPTS attempts for $model" >&2
  return 1
}

# Count events of a given type in a condensed trace (one JSON object per line).
count_trace_events() {
  python3 - "$1" "$2" <<'PY'
import json
import sys

count = 0
try:
    lines = open(sys.argv[1], encoding="utf-8")
except OSError:
    lines = []  # no trace (e.g. host mode) -> zero events
for line in lines:
    line = line.strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except ValueError:
        continue
    if event.get("type") == sys.argv[2]:
        count += 1
print(count)
PY
}

# Perform a single implement + judge run and collect its results.
# Assumes cwd is the task directory and the task directory is clean.
execute_run() {
  local model="$1" run="$2" run_dir="$3"
  RUN_DIR="$run_dir"
  mkdir -p "$RUN_DIR"

  echo "==> Run $run/$RUNS: implementer $model"
  # Sample peak system RAM (MB) for the duration of the implementer stage, so a
  # run's footprint is recorded alongside its score and time.
  local ram_out ram_stop ram_pid implement_peak_ram_mb
  ram_out="$(mktemp)"; ram_stop="$(mktemp)"; rm -f "$ram_stop"
  ram_sampler "$ram_out" "$ram_stop" &
  ram_pid=$!
  local implement_rc=0
  SECONDS=0
  run_implementer "$model" || implement_rc=$?
  local implement_seconds=$SECONDS
  touch "$ram_stop"
  wait "$ram_pid" 2>/dev/null || true
  implement_peak_ram_mb="$(cat "$ram_out" 2>/dev/null || true)"
  [[ "$implement_peak_ram_mb" =~ ^[0-9]+$ ]] || implement_peak_ram_mb=0
  rm -f "$ram_out" "$ram_stop"
  if (( implement_rc != 0 )); then
    return "$implement_rc"
  fi
  local implement_cost
  implement_cost="$(last_cost)"
  # Implementation effort, read from the condensed trace: agent steps and the
  # number of tool calls they contained.
  local implement_steps implement_tools
  implement_steps="$(count_trace_events "$run_dir/implementer.jsonl" step_start)"
  implement_tools="$(count_trace_events "$run_dir/implementer.jsonl" tool)"
  echo "==> Run $run/$RUNS: implement time $(fmt_duration "$implement_seconds")  cost: \$$implement_cost  steps: $implement_steps  tools: $implement_tools"

  mkdir -p "$run_dir"

  # Independent judge panel: each judge evaluates the same project in its own
  # session. Their verdicts are collected per judge and aggregated.
  local judge_count=${#JUDGE_MODELS[@]}
  local judge_idx=0 judge_rc=0
  local judge_seconds_total=0
  local judge_cost_total="0"
  local -a judge_costs=()
  for judge_model in "${JUDGE_MODELS[@]}"; do
    judge_idx=$((judge_idx + 1))
    echo "==> Run $run/$RUNS: judge $judge_idx/$judge_count  $judge_model"

    # Every judge must see the same pristine database. The implementer (and a
    # previous judge) may have left test data behind, which would otherwise bias
    # the next evaluation.
    reset_db

    # Only the judge's verdict counts: drop any JUDGE.md the implementer or a
    # previous judge may have left behind.
    rm -f JUDGE.md
    SECONDS=0
    judge_rc=0
    oc_run "judge-$judge_idx" --model "$judge_model" --agent judge --auto \
      "$(cat "$JUDGE_COMMAND")" || judge_rc=$?
    judge_seconds_total=$((judge_seconds_total + SECONDS))
    local judge_cost
    judge_cost="$(last_cost)"
    judge_costs+=("$judge_cost")
    judge_cost_total="$(python3 -c "print($judge_cost_total + $judge_cost)")"
    echo "==> Run $run/$RUNS: judge $judge_idx time $(fmt_duration "$SECONDS")  cost: \$$judge_cost"

    # A post-completion provider error makes OpenCode exit non-zero even though
    # the verdict was written; keep it. Without a verdict, skip this judge.
    if [[ $judge_rc -ne 0 && ! -f JUDGE.md ]]; then
      echo "!!! judge $judge_idx ($judge_model) failed (exit $judge_rc) without writing JUDGE.md" >&2
      continue
    fi
    if [[ $judge_rc -ne 0 ]]; then
      echo "!!! judge $judge_idx exited $judge_rc but wrote JUDGE.md; keeping the verdict" >&2
    fi
    if [[ -f JUDGE.md ]]; then
      mv JUDGE.md "$run_dir/JUDGE-$judge_idx.md"
    fi
  done

  # Aggregate the judges' scores and write the run's metrics. The per-judge
  # scores are kept alongside the mean, min and max.
  local judge_models_csv judge_costs_csv
  judge_models_csv="$(IFS=,; echo "${JUDGE_MODELS[*]}")"
  judge_costs_csv="$(IFS=,; echo "${judge_costs[*]}")"
  python3 - "$run_dir" "$TASK_DIR_ABS" "$run" "$model" \
      "$implement_seconds" "$judge_seconds_total" "$implement_cost" "$judge_cost_total" \
      "$implement_steps" "$implement_tools" "$judge_models_csv" "$judge_costs_csv" \
      "$IMPLEMENT_ATTEMPTS_USED" "$IMPLEMENT_ATTEMPT_SECONDS" "$implement_peak_ram_mb" <<'PY'
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

run_dir = Path(sys.argv[1])
task = sys.argv[2]
run = int(sys.argv[3])
implement_model = sys.argv[4]
implement_seconds = int(sys.argv[5])
judge_seconds = int(sys.argv[6])
implement_cost = float(sys.argv[7])
judge_cost = float(sys.argv[8])
implement_steps = int(sys.argv[9])
implement_tools = int(sys.argv[10])
judge_models = sys.argv[11].split(",") if sys.argv[11] else []
judge_costs = [float(c) for c in sys.argv[12].split(",")] if sys.argv[12] else []
implement_attempts = int(sys.argv[13])
implement_attempt_seconds = [int(s) for s in sys.argv[14].split()] if sys.argv[14] else []
implement_peak_ram_mb = int(sys.argv[15])


def fmt_duration(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def extract(path: Path) -> float | None:
    """Weighted overall score from a verdict (FINAL_SCORE, else the prose line).

    The score line should be plain, but judges occasionally wrap it in Markdown
    (e.g. ``**FINAL_SCORE: 96.0**``), so surrounding emphasis and punctuation are
    tolerated.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    scores = []
    for line in text.splitlines():
        stripped = line.strip().strip("*_`>#- \t").strip().rstrip(".")
        match = re.match(r"FINAL_SCORE:\s*(\d+(?:\.\d+)?)$", stripped)
        if match:
            scores.append(float(match.group(1)))
    if scores:
        return scores[-1]
    prose = re.findall(r"Weighted overall score:\s*(\d+(?:\.\d+)?)\s*/\s*100", text)
    return float(prose[-1]) if prose else None


judges = [
    {
        "judge_model": model,
        "score": extract(run_dir / f"JUDGE-{index}.md"),
        "cost_usd": judge_costs[index - 1] if index - 1 < len(judge_costs) else None,
    }
    for index, model in enumerate(judge_models, start=1)
]
values = [judge["score"] for judge in judges if judge["score"] is not None]
metrics = {
    "task": task,
    "run": run,
    "implement_model": implement_model,
    "judge_models": judge_models,
    "judge_score": round(sum(values) / len(values), 6) if values else None,
    "judge_score_min": min(values) if values else None,
    "judge_score_max": max(values) if values else None,
    "judge_scores": judges,
    "implement_seconds": implement_seconds,
    "judge_seconds": judge_seconds,
    "implement_time": fmt_duration(implement_seconds),
    "judge_time": fmt_duration(judge_seconds),
    "implement_steps": implement_steps,
    "implement_tool_calls": implement_tools,
    "implement_attempts": implement_attempts,
    "implement_attempt_seconds": implement_attempt_seconds,
    "implement_peak_ram_mb": implement_peak_ram_mb,
    "implement_cost_usd": implement_cost,
    "judge_cost_usd": judge_cost,
    "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
(run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
for judge in judges:
    print(f"  judge {judge['judge_model']}: {judge['score']}")
print(f"  aggregate judge_score: {metrics['judge_score']}")
print(f"  implement: {implement_attempts} attempt(s) {implement_attempt_seconds}  peak RAM {implement_peak_ram_mb} MB")
if not values:
    sys.exit(1)
PY
}

RUNS=1
while getopts ":n:" opt; do
  case "$opt" in
    n) RUNS="$OPTARG" ;;
    \?) echo "error: unknown option -$OPTARG" >&2; exit 2 ;;
    :) echo "error: option -$OPTARG requires an argument" >&2; exit 2 ;;
  esac
done
shift $((OPTIND - 1))

if [[ $# -lt 2 ]]; then
  echo "usage: $PROGRAM_NAME [-n runs] <task-directory> <implement-model>..." >&2
  exit 2
fi

if ! [[ "$RUNS" =~ ^[1-9][0-9]*$ ]]; then
  echo "error: -n must be a positive integer (got '$RUNS')" >&2
  exit 2
fi

TASK_DIR="$1"
shift
MODELS=("$@")

# Warn about a requested cloud model whose provider has no credential in the
# env file or the environment (a clearer message than a mid-run 401).
for model in "${MODELS[@]}"; do
  case "$model" in
    deepinfra/*) has_credential DEEPINFRA_API_KEY || \
      echo "warning: $model needs DEEPINFRA_API_KEY (set it in $ENV_FILE)" >&2 ;;
    anthropic/*) has_credential ANTHROPIC_API_KEY || \
      echo "warning: $model needs ANTHROPIC_API_KEY (set it in $ENV_FILE)" >&2 ;;
  esac
done

# The judge panel runs regardless of the implementer, so its providers need
# credentials too (the default panel uses DeepInfra).
for judge_model in "${JUDGE_MODELS[@]}"; do
  case "$judge_model" in
    deepinfra/*) has_credential DEEPINFRA_API_KEY || \
      echo "warning: judge $judge_model needs DEEPINFRA_API_KEY (set it in $ENV_FILE)" >&2 ;;
    anthropic/*) has_credential ANTHROPIC_API_KEY || \
      echo "warning: judge $judge_model needs ANTHROPIC_API_KEY (set it in $ENV_FILE)" >&2 ;;
  esac
done

# The task directory is a git-ignored working area, populated from the
# challenge's init state before every run. Create it if a fresh clone does not
# have it yet, so the benchmark can be started straight from a clone.
mkdir -p "$TASK_DIR"

TASK_DIR_ABS="$(cd "$TASK_DIR" && pwd -P)"
RESULTS_DIR="$(dirname "$TASK_DIR_ABS")/$RESULTS_NAME"
# Challenge name (the task directory's parent) selects the init state and the
# matching judge command.
CHALLENGE="$(basename "$(dirname "$TASK_DIR_ABS")")"
JUDGE_COMMAND="$REPO_ROOT/.opencode/commands/judge-$CHALLENGE.md"
if [[ ! -f "$JUDGE_COMMAND" ]]; then
  echo "error: no judge command for challenge '$CHALLENGE' ($JUDGE_COMMAND)" >&2
  exit 2
fi

if [[ -n "$IMPLEMENT_OVERLAY_DIR" && ! -d "$IMPLEMENT_OVERLAY_DIR" ]]; then
  echo "error: implementer overlay directory not found: $IMPLEMENT_OVERLAY_DIR" >&2
  exit 2
fi

# The OpenCode config mounted into the container. It points the Ollama provider
# at the host (reachable as host.docker.internal) and disables web search, so the
# agent is evaluated on development alone.
# Temporary-file base, without a trailing slash (macOS TMPDIR ends in one).
TMP_BASE="${TMPDIR:-/tmp}"; TMP_BASE="${TMP_BASE%/}"

CONTAINER_CONFIG="$(mktemp "$TMP_BASE/opencode-container-config.XXXXXX")"
cat > "$CONTAINER_CONFIG" <<'EOF'
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "ollama": { "settings": { "baseURL": "http://host.docker.internal:11434/v1" } }
  },
  "websearch": false
}
EOF

# Per-stage project overlays: the implementer gets its configured agent overlay
# (empty by default, so it uses the built-in `build` agent; or a copy of
# IMPLEMENT_OVERLAY_DIR), the judge gets only its own agent. The prompts are
# passed as the message argument, so neither stage can read the other's
# instructions.
IMPL_OPENCODE_DIR="$(mktemp -d "$TMP_BASE/opencode-impl.XXXXXX")"
JUDGE_OPENCODE_DIR="$(mktemp -d "$TMP_BASE/opencode-judge.XXXXXX")"
mkdir -p "$JUDGE_OPENCODE_DIR/agents"
cp "$REPO_ROOT/.opencode/agents/judge.md" "$JUDGE_OPENCODE_DIR/agents/judge.md"
trap 'rm -f "$CONTAINER_CONFIG"; rm -rf "$IMPL_OPENCODE_DIR" "$JUDGE_OPENCODE_DIR"' EXIT
if [[ -n "$IMPLEMENT_OVERLAY_DIR" ]]; then
  cp -a "$IMPLEMENT_OVERLAY_DIR/." "$IMPL_OPENCODE_DIR/"
fi

echo "==> Isolation: container ($CONTAINER_IMAGE)"

cd "$TASK_DIR"
clear_task_dir

FAILED=0
for model in "${MODELS[@]}"; do
  MODEL_RESULTS_DIR="$RESULTS_DIR/$(model_id "$model")"
  echo "=================================================================="
  echo "==> Model: $model"
  echo "==> Results: $MODEL_RESULTS_DIR"
  echo "=================================================================="

  for (( run = 1; run <= RUNS; run++ )); do
    RUN_DIR="$MODEL_RESULTS_DIR/run-$run"

    # A run is complete once its metrics.json exists (written last).
    if [[ -f "$RUN_DIR/metrics.json" ]]; then
      echo "==> Run $run/$RUNS: already complete, skipping"
      continue
    fi

    # Before each run: restore the database and the task directory to their
    # pristine state.
    reset_db
    reset_task_dir

    # Run in a subshell with errexit so a failure aborts this run but not the
    # batch. (Note: an `if (...)` condition would disable errexit inside.)
    set +e
    ( set -euo pipefail; execute_run "$model" "$run" "$RUN_DIR" )
    rc=$?
    set -e

    # After each run: empty the task directory so agent-generated code is never
    # left behind (and cannot be committed).
    clear_task_dir

    if [[ $rc -eq 0 ]]; then
      echo "==> Run $run/$RUNS: results written to $RUN_DIR"
    else
      echo "!!! Run $run/$RUNS FAILED (exit $rc); continuing" >&2
      FAILED=1
    fi
  done
done

if [[ $FAILED -ne 0 ]]; then
  echo "==> Done with failures. Results under $RESULTS_DIR" >&2
  exit 1
fi

echo "==> Done. Results under $RESULTS_DIR"
