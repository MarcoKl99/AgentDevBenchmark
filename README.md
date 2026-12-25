# Agentic Coding Benchmark 💪

[![CI](https://github.com/MarcoKl99/AgentDevBenchmark/actions/workflows/ci.yml/badge.svg)](https://github.com/MarcoKl99/AgentDevBenchmark/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A benchmark for evaluating local and cloud AI coding agents on realistic
enterprise software-engineering tasks.

> *How close does the best model you can host locally — 4-bit quantized, on a
> single workstation beside your own stack — come to the same model generation
> served at provider scale?*

## Research question

Cloud models give top-tier quality, but they cost money and their infrastructure
is outside the developer's control. A local model costs nothing per token and
runs entirely on hardware the developer controls, but it has to share one
workstation with the developer's own stack — minikube, Postgres, web servers.
This benchmark measures how close the local option gets across five axes:
**quality, cost, latency, throughput and memory footprint**.

Control itself is deliberately *not* measured: it is a qualitative property of
self-hosting — owning the data, pinning the exact model version, being able to
measure, improve and extend. Quantifying it (for example provider availability
over time) would need a long-running study this benchmark does not attempt.

## The challenge

| # | Challenge | Description |
|---|---|---|
| 01 | Catalog API | Build a read-only REST API over an existing relational database. |

**Challenge 01 — Catalog API** is a greenfield task: build a read-only REST API
(FastAPI) over a provided e-commerce PostgreSQL database (categories, products,
customers, orders, order-items) — ten endpoints with pagination, filtering and
sorting, a layered architecture, tests and a README.

The scope is deliberately small, but it is graded against a **strict,
production-grade standard**: robustness (no request may produce an unhandled
server error), correctness (aggregations, monetary precision, date semantics)
and test integrity. Each challenge ships a reproducible starting environment — a
seeded database plus `task.md` (what to build) and `AGENTS.md` (the engineering
standard to meet) — and is graded by an independent **LLM-as-a-judge panel**.
All datasets are synthetic.

## Models

The implementers are three **generation-matched Qwen pairs**: for each
generation, the best model that runs on a single workstation against the same
family served at provider scale. Staying within one family removes the
architecture as a confound, so the comparison is about the *deployment*, not the
lineage.

| Generation | Local (in-house) | Cloud (provider scale) |
|---|---|---|
| Qwen 3.5 | `qwen3.5:35b-a3b-nvfp4` | `Qwen3.5-397B-A17B` |
| Qwen 3.8 | `qwen3.8:27b-nvfp4` | `Qwen3.8-Max` |
| Qwen 4 | `qwen4:35b-a3b-nvfp4` | `Qwen4-Max` |

The local arm runs on Ollama via **MLX** at **NVFP4** (4-bit) precision, so the
model fits *beside* a developer's own stack on a single 128 GB workstation. Each
local model is also run at its native **bf16** precision as a reference arm,
which answers what unquantised precision buys. The cloud models are served by
DeepInfra.

Local footprints (`ollama list` / `ollama show`):

| Model | Parameters | bf16 | NVFP4 | Max context |
|---|---:|---:|---:|---:|
| `qwen3.5:35b-a3b` | 35.1 B | 70 GB | 22 GB | 262 144 |
| `qwen3.8:27b` | 27.8 B | 55 GB | 18 GB | 262 144 |
| `qwen4:35b-a3b` | 56.8 B | 113 GB | 36 GB | 1 048 576 |

At bf16 the largest of these occupies 113 GB of the 128 GB machine, leaving no
room for a development stack — which is what motivates the NVFP4 arm.

## Setup

- Install [OpenCode](https://opencode.ai).
- Put the provider credentials in a git-ignored `.env` (see `.env.example`);
  they are passed to the container with `docker --env-file`:
  ```bash
  cp .env.example .env && chmod 600 .env
  ```
  `DEEPINFRA_API_KEY` covers the cloud models (implementer and judge),
  `ANTHROPIC_API_KEY` is optional (e.g. Claude), and local Ollama models need
  no credentials.
- Build the agent image once:
  ```bash
  docker build -t opencode-bench:latest docker/agent
  ```
- Start the challenge database (the harness recreates it before every run):
  ```bash
  cd 01-catalog-api/infrastructure && docker compose up -d
  ```

## Usage

```bash
scripts/benchmark.sh [-n runs] <task-directory> <implement-model>...
```

```bash
# one model, N runs
scripts/benchmark.sh -n <runs> 01-catalog-api/task "deepinfra/Qwen/Qwen4-Max#high"

# a full lineup, run in sequence (convenient for unattended batches)
scripts/benchmark.sh -n <runs> 01-catalog-api/task \
  "deepinfra/Qwen/Qwen3.5-397B-A17B" \
  "deepinfra/Qwen/Qwen3.8-Max" \
  "deepinfra/Qwen/Qwen4-Max#high" \
  "ollama/qwen3.5:35b-a3b-nvfp4" \
  "ollama/qwen3.8:27b-nvfp4" \
  "ollama/qwen4:35b-a3b-nvfp4"
```

- Models are positional; **quote each** because the optional `#variant` suffix
  (a reasoning-effort level) would otherwise be interpreted by the shell. The
  levels are model-specific, so use `#high` only where the model advertises it.
- `-n runs` repeats the full cycle per model. Completed runs are detected by
  their `metrics.json`, so raising `-n` resumes instead of restarting.
- A failing run is logged and the batch continues with the next one.

### Static multi-agent

The **static multi-agent** configuration (Planner, Developer, Tester, Reviewer)
has the same interface and the identical judge panel:

```bash
scripts/benchmark_multi_agent.sh [-n runs] <task-directory> <implement-model>...
```

```bash
# static multi-agent, N runs
scripts/benchmark_multi_agent.sh -n <runs> 01-catalog-api/task "deepinfra/Qwen/Qwen4-Max#high"
```

An orchestrator primary agent delegates to the four role subagents; every
agent runs on the model passed on the command line (subagents inherit it). The
agent definitions live in `.opencode/multi-agent/agents/` and are mounted only
into the implementer stage. Results are kept separate under
`01-catalog-api/results-multi-agent/<model-id>/<run-id>/`.

The orchestrator is read-only — `edit`, `shell` and `execute` (Code Mode) are
denied — and delegates command execution and file changes to the background
subagents. After launching a subagent it ends its turn and continues when a
`<background-result kind="subagent">` message arrives; the prompt states this
protocol explicitly because smaller models otherwise poll and never receive the
result.

## How a run works

Each run has two stages, each in its own container that sees **only the task
directory** (the repository and the host home tree are unreachable):

1. **Implement** — the given model, using the built-in `build` agent (or the
   static multi-agent orchestrator with its role subagents), implements
   `task.md`. The prompt is fixed: *read `@AGENTS.md` and `@task.md` and
   implement the given task.*
2. **Judge** — an independent panel (default `GLM-5.3` and
   `DeepSeek-V4.1-Flash-1214`) evaluates the result. Each judge runs its own
   read-only session, never sees the implementation transcript, and ends with a
   machine-readable `FINAL_SCORE:`. Scores are aggregated (mean, min/max and the
   per-judge scores).

Credentials are injected via `--env-file` and the host's OpenCode state is never
mounted. Ollama and PostgreSQL stay on the host and are reached through
`host.docker.internal`. Web search is disabled, so the agent is judged on its own
development work. A per-stage wall-clock limit (`STAGE_TIMEOUT`, default two
hours) guards against hangs.

Results land in `01-catalog-api/results/<model-id>/<run-id>/` for the
single-agent configuration (or `results-multi-agent/` for the static multi-agent
one) — `metrics.json`, `JUDGE-<n>.md`, and a condensed trace per stage. The task
directory and the database are reset before every run, so each starts from the
same pristine state. The results directories are git-ignored; only the
aggregated [`RESULTS.md`](RESULTS.md) is committed.

## Methodology

- **Design:** three generation-matched Qwen pairs. The family and generation are
  held fixed; **size** (workstation-scale vs provider flagship) and **precision**
  (4-bit NVFP4 vs the provider's, which is unknown) vary. A native-precision
  **bf16** run of each local model is a reference arm: `local bf16 → local NVFP4`
  isolates precision, `local NVFP4 → cloud` adds size and serving.
- **Scoring:** each judge scores the project 0–100 against a weighted rubric
  (functional correctness, requirement compliance, code quality, architecture,
  test quality, security & robustness).
- **Metrics:** judge score, implement time, generation throughput (tokens per
  second, output + reasoning over generation-bound steps), peak memory, step
  count, tool-call count and cost.
- **Aggregation:** mean ± 95% CI (Student's *t*) and median ± bootstrap CI, by
  `scripts/process_results.py`.

## Judge

The evaluation criteria, the weighted rubric (0–100) and a task-specific focus
are defined in
[`.opencode/commands/judge-01-catalog-api.md`](.opencode/commands/judge-01-catalog-api.md).
The judge verifies the functional and robustness requirements **by execution** —
starting the service and probing it directly — and inspects the source to score
code quality and architecture. The same panel and prompt are used across all
runs, and model identities are removed from the input where possible to reduce
bias.

**Panel:** `zai-org/GLM-5.3`, `deepseek-ai/DeepSeek-V4.1-Flash-1214` ·
**Score range:** 0–100 · **Cloud hosting:** DeepInfra, Anthropic

## Results

Task 1 (Catalog API) results are in [`RESULTS.md`](RESULTS.md): nine model arms
(three local NVFP4, three local bf16 reference, three cloud), reported as mean ±
95% CI and median ± bootstrap CI.

## Repository layout

```text
.
├── .opencode/                          agent & prompt definitions
│   ├── agents/
│   │   └── judge.md                    read-only judge agent
│   ├── multi-agent/
│   │   └── agents/                     static multi-agent role agents
│   ├── commands/
│   │   ├── implement.md                implementer prompt
│   │   └── judge-01-catalog-api.md     judge prompt + rubric
│   └── opencode.jsonc                  secret-protection policy
├── 01-catalog-api/                     Challenge 01 (Catalog API)
│   ├── infrastructure/                 database (Docker Compose + init SQL)
│   ├── results/                        generated runs (git-ignored)
│   ├── results-multi-agent/            generated multi-agent runs (git-ignored)
│   └── task/                           agent workspace (git-ignored)
├── docker/agent/Dockerfile             agent container image
├── init-states/01-catalog-api/         fixed starting files (task.md, AGENTS.md)
├── scripts/
│   ├── benchmark.sh                    harness (implement + judge panel)
│   ├── benchmark_multi_agent.sh        static multi-agent harness wrapper
│   ├── process_results.py              mean/median + 95% CI aggregation
│   ├── plot_results.py                 overview chart
│   ├── condense_stream.py              condense the event stream into a trace
│   └── render_stream.py                render the stream as a readable log
├── tests/                              harness unit tests
├── LICENSE
├── README.md                           this document
├── RESULTS.md                          aggregated results
├── TASK.md                             the benchmark task
├── pyproject.toml
└── uv.lock
```

## Infrastructure

Apple Mac Studio M5 Max (128 GB) · Ollama for local models · DeepInfra and
Anthropic for cloud models · OpenCode · Docker for the isolated agent container.

## License

Released under the [MIT License](LICENSE).
