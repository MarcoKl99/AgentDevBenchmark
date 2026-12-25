# PROJECT.md — Project profile

## 1. Identity & vision

- **Project name:** AgentDevBenchmark (Python project `agentic-coding-benchmark`;
  repository `MarcoKl99/AgentDevBenchmark`).
- **Vision:** Measure how close the best model a developer can host locally —
  4-bit (NVFP4) on a single workstation beside their own stack — comes to the
  same model generation served at provider scale on realistic enterprise
  software-engineering tasks, across quality, cost, latency, throughput and
  memory footprint.
- **Current goal:** Challenge 01 (Catalog API) single-agent runs are complete
  and reported in `RESULTS.md` (nine model arms). Per `EXTENSION.md`, the next
  step is to extend the harness to evaluate multi-agent configurations
  (Self-Reflection, Static Multi-Agent, Dynamic Multi-Agent), reusing the
  single-agent results as reference and keeping the LLM-as-a-judge grading
  identical.

## 2. Audience & guardrails

**Audience:** the benchmark operator/researcher running runs on a single
workstation (Apple Mac Studio M5 Max, 128 GB; Ollama for local models, DeepInfra
and Anthropic for cloud models, Docker for the isolated agent container), plus
developers/researchers reproducing or extending the benchmark. Implementer and
judge agents run inside containers that see only the task directory.

**Non-negotiable, checkable guardrails:**

1. **Secrets are never handled.** Never read, print, list or inspect `.env` or
   any credential store (enforced by `.opencode/opencode.jsonc`). Never put
   secrets in code, tests, docs, comments, commits, PRs, issues or logs.
   `.env.example` is the only credential-shape reference.
2. **Grading stays fixed for the extension.** The judge panel (default
   `deepinfra/zai-org/GLM-5.3#high`, `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1214#high`),
   the judge prompt/rubric and the aggregation must remain identical to the
   single-agent evaluation (`EXTENSION.md`).
3. **Pristine, identical starting state.** The task directory is reset from
   `init-states/<challenge>/` before every run and emptied after; the database is
   recreated from seed before every run. The fixed init-state, schema and seed
   data must never be modified.
4. **Isolation.** The agent container sees only the task directory; the
   repository (`init-states/`) and the host's OpenCode data directory
   (credentials and sessions) are never mounted; web search is disabled;
   credentials pass only via `docker --env-file`.
5. **Evidence only.** Never claim a result, score or verification that was not
   actually produced; no invented numbers. The judge must verify requirements by
   execution and support findings with concrete file/line references.
6. **Synthetic data only.** All datasets are synthetic; the task is a
   domain-neutral, non-critical e-commerce back-office. Never claim real customer
   data or critical-infrastructure use.
7. **Test integrity.** Never bypass, disable or weaken tests to achieve passing
   results. The harness tests must pass in CI, and pytest must never collect the
   task-tree tests (`testpaths = ["tests"]` in `pyproject.toml`).
8. **No external network** without explicit instruction, beyond the benchmark's
   own provider/LLM calls.

## 3. Read-only inputs

Never modify these; read them only as inputs:

- `init-states/` — the fixed starting files for each challenge, e.g.
  `init-states/01-catalog-api/task.md` and `init-states/01-catalog-api/AGENTS.md`
  (copied into the task directory before every run). These are the task
  description and engineering standard for the benchmarked agents, not
  development contracts for this repository.
- `01-catalog-api/infrastructure/` — the provided database:
  `docker-compose.yaml`, `init/01-schema.sql`, `init/02-seed.sql`. The target
  application must not modify the schema or the data.
- `.opencode/commands/judge-*.md` and `.opencode/agents/judge.md` — the grading
  assets (prompt, rubric, read-only judge agent); not changed while the
  extension requires identical grading.
- `.env` (local, git-ignored) — never read at all; `.env.example` is the
  readable reference for variable names.
- External systems consumed read-only: host Ollama models, DeepInfra and
  Anthropic provider APIs; the host OpenCode data directory (never mounted).

## 4. Stack & layout

**Languages & frameworks:**

- Python 3.13.18 pinned in `.python-version` (and in the agent image
  `python:3.13.18-slim`), dependency management with `uv` (`pyproject.toml`,
  `uv.lock`; `package = false`; `uv.workspace.exclude = ["*/task"]`).
  Dependencies: `matplotlib>=3.9`, `scipy>=1.14`; dev: `pytest>=8`.
- Bash harness (`scripts/benchmark.sh`), Docker (`docker/agent/Dockerfile` with
  OpenCode 2 pinned to 2.4.3), PostgreSQL 17 via Docker Compose.
- OpenCode agent/command definitions under `.opencode/`.

**Layout:**

```text
.
├── .opencode/
│   ├── PROJECT.md                         project profile (this file)
│   ├── agents/judge.md                    read-only judge agent
│   ├── multi-agent/agents/                static multi-agent role agents
│   ├── commands/implement.md              implementer prompt
│   ├── commands/judge-01-catalog-api.md   judge prompt + rubric
│   └── opencode.jsonc                     secret-protection policy
├── 01-catalog-api/
│   ├── infrastructure/                    PostgreSQL (compose + init SQL)
│   ├── results/                           generated runs (git-ignored)
│   ├── results-multi-agent/               generated multi-agent runs (git-ignored)
│   └── task/                              agent workspace (git-ignored)
├── docker/agent/Dockerfile                agent container image
├── init-states/01-catalog-api/            fixed starting files (task.md, AGENTS.md)
├── scripts/
│   ├── benchmark.sh                       harness (implement + judge panel)
│   ├── benchmark_multi_agent.sh           static multi-agent harness wrapper
│   ├── process_results.py                 mean/median + 95% CI aggregation
│   ├── plot_results.py                    overview chart
│   ├── condense_stream.py                 condense event stream into a trace
│   └── render_stream.py                   render stream as a readable log
├── tests/                                 harness unit tests
├── .github/workflows/ci.yml               CI
├── AGENTS.md  README.md  TASK.md  EXTENSION.md  RESULTS.md  LICENSE
└── pyproject.toml  uv.lock  .python-version  .env.example
```

**Entry points / services:**

- `scripts/benchmark.sh [-n runs] <task-directory> <implement-model>...` — main
  harness: implementer stage, then independent judge panel, per model and run.
- `scripts/benchmark_multi_agent.sh [-n runs] <task-directory> <implement-model>...`
  — same harness with the static multi-agent implementer (orchestrator +
  planner/developer/tester/reviewer subagents, all on the passed model); same
  judge panel, results under `results-multi-agent/`.
- `scripts/process_results.py <model-results-dir>` → `metrics_processed.json`;
  `scripts/plot_results.py` → `charts/overview.png`.
- `scripts/render_stream.py` and `scripts/condense_stream.py` — stdin/stdout
  filters for the `opencode run --format json` event stream (stdlib only).
- `.opencode/commands/implement.md` (implementer prompt),
  `.opencode/commands/judge-01-catalog-api.md` (judge prompt + rubric),
  `.opencode/agents/judge.md` (read-only judge agent).
- `.github/workflows/ci.yml` — `uv sync --locked` then `uv run pytest -q`.
- `01-catalog-api/infrastructure/docker-compose.yaml` — PostgreSQL container
  `ecommerce_postgres`, `127.0.0.1:5432`.

## 5. Boundary rules

- **Harness ↔ agent container:** the agent runs inside the `docker/agent` image
  with only the task directory mounted at `/workspace`. Never mount the
  repository, the host home tree, or the host OpenCode data directory. Host
  Ollama and PostgreSQL are reached via `host.docker.internal`. Credentials cross
  only through `docker --env-file .env` (host mode `CONTAINER=0` uses the
  ambient environment); each stage gets its own private, ephemeral OpenCode data
  directory.
- **Implementer ↔ judge:** separate OpenCode sessions; a judge never sees the
  implementation transcript. The judge agent is read-only: `edit` is denied on
  `*` and allowed only on `JUDGE.md`; it must not modify source and must score
  only from evidence in the working directory.
- **Repository ↔ task workspace:** `*/task/` is generated from
  `init-states/<challenge>/` before each run and emptied after; it is
  git-ignored and excluded from the uv workspace. Never treat it as source or
  hand-edit it.
- **Harness ↔ generated outputs:** `01-catalog-api/results/` and
  `01-catalog-api/task/` are written by the harness (git-ignored); never
  hand-edit them or treat them as source. Only the aggregated `RESULTS.md` is
  committed.
- **Target app ↔ database:** the app built inside the task directory reads the
  provided PostgreSQL database only (no schema/data changes), reads its
  connection from environment variables (`DB_HOST`, …), never hardcodes them, and
  follows the required layered architecture (API → service → repository).
- **Scripts ↔ tests:** the tests import `scripts/*.py` by inserting `scripts/`
  on `sys.path`; `pyproject.toml` restricts pytest to `tests/` so the task-tree
  tests are never collected here. `render_stream.py`/`condense_stream.py` stay
  standard-library only so `benchmark.sh` can pipe container output through the
  host `python3`.
- **Secrets never cross any boundary:** no secret in code, tests, docs, commits,
  logs, or the task directory.

## 6. Commands

Exact commands, as defined by the repository (no substitutions):

- **Install dependencies:** `uv sync --locked` (CI) — `uv sync` per
  `pyproject.toml` for a fresh local `.venv`.
- **Test:** `uv run pytest -q` (CI). `uv run pytest` per `pyproject.toml`.
- **Lint / type-check:** none configured (no ruff/mypy/pre-commit config; CI
  runs only the test suite).
- **Build:** no Python build (`package = false`); agent image:
  `docker build -t opencode-bench:latest docker/agent`
- **Run the benchmark:**
  `scripts/benchmark.sh [-n runs] <task-directory> <implement-model>...`
  e.g. `scripts/benchmark.sh -n 5 01-catalog-api/task "deepinfra/Qwen/Qwen4-Max#high"`
- **Run the static multi-agent benchmark:**
  `scripts/benchmark_multi_agent.sh [-n runs] <task-directory> <implement-model>...`
  e.g. `scripts/benchmark_multi_agent.sh -n 5 01-catalog-api/task "deepinfra/Qwen/Qwen4-Max#high"`
- **Start the challenge database:**
  `cd 01-catalog-api/infrastructure && docker compose up -d`
- **Process results:**
  `uv run python scripts/process_results.py <model-results-dir>`
- **Plot results:** `uv run python scripts/plot_results.py`
- **Render / condense a stream:**
  `python3 scripts/render_stream.py [--no-color] [--full]` (stdin);
  `python3 scripts/condense_stream.py < raw.jsonl > condensed.jsonl`

## 7. Binding contracts

The authoritative specifications; read them in full and never invent what they
omit:

- `.opencode/commands/judge-*.md` — the judge prompt, weighted rubric (0–100)
  and task-specific focus.
- `.opencode/commands/implement.md` — the fixed implementer prompt.
- `.opencode/agents/judge.md` — the read-only judge agent definition.
- `EXTENSION.md` — multi-agent extension requirements; grading must stay
  identical.
- `TASK.md` — task anatomy and principles; `README.md` — purpose, methodology,
  usage and layout.
- `AGENTS.md` — engineering rules; `pyproject.toml`, `uv.lock`, `.python-version`
  — interpreter and dependency contract.

## 8. Enabled specialists

Core team only: **lead**, **coder**, **reviewer**. No domain specialists are
enabled; all three stay dormant (and are disabled in
`.opencode/opencode.jsonc`).

- [ ] `security` — dormant.
- [ ] `performance` — dormant.
- [ ] `ux-accessibility` — dormant.

## 9. Definition of done

The smallest set of checks that proves a piece of work is correct and complete:

- `uv run pytest -q` passes locally (currently 63 tests) — the same command CI
  runs.
- Any changed script or command was actually executed and its output observed;
  no claim without proof.
- Secret-protection invariants intact: `.env` never read; `.env.example` is the
  only credential reference; no secret in code, tests, docs, commits or logs.
- Fixed inputs untouched: `init-states/**`, `01-catalog-api/infrastructure/**`;
  judge prompt/rubric unchanged unless explicitly in scope.
- Isolation invariants intact: container mounts only the task directory, host
  OpenCode state never mounted, web search disabled, judge read-only (only
  `JUDGE.md` editable).
- Docs updated to match behaviour (`README.md`, `TASK.md`, `EXTENSION.md` as
  relevant); no invented numbers; results only from real runs.
- Commit follows Conventional Commits; `*/task/` is not committed.

## 10. Conventions

- **Commit messages:** Conventional Commits — `<type>(<scope>): <summary>`,
  imperative mood, lower case, no trailing period; `!` and a `BREAKING CHANGE:`
  footer for breaking changes. Observed in history: `fix:`, `docs:`,
  `Initial commit: …`.
- **Branching / review:** work on `main`; changes land through pull requests.
  CI (`.github/workflows/ci.yml`) runs `uv sync --locked` and `uv run pytest -q`
  on pull requests and pushes to `main`.
- **Other conventions:** `*/task/` is transient and git-ignored; `results/` is
  git-ignored and only the aggregated `RESULTS.md` is committed; `.env` is
  git-ignored and `.env.example` documents the credential names; maintain
  `.gitignore`; no external network without explicit instruction.
