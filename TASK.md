# Task

The benchmark evaluates local vs. cloud coding agents on a single, realistic
enterprise engineering ticket, graded by an independent **LLM-as-a-Judge**
panel.

## 01 — Catalog API · *Build*

- **Ticket:** build a read-only REST API (FastAPI) over the provided e-commerce
  PostgreSQL database (categories, products, customers, orders, order-items).
- **Init-state:** the database plus `task.md` (what to build) and `AGENTS.md`
  (the engineering standard to meet).
- **Deliverable:** a layered FastAPI application, tests and a README.
- **Evaluation:** an independent two-judge panel applying strict,
  production-grade criteria (correctness, robustness, test integrity).
- **Skill:** greenfield build, SQL, API design.

## Anatomy

- `init-states/<challenge>/` — the fixed starting files (`task.md`, `AGENTS.md`).
- `<challenge>/infrastructure/` — the database (compose + init SQL).
- `.opencode/commands/judge-<challenge>.md` — the judge prompt.

## Principles

- **One realistic ticket** — a single unit of work, not "build everything in one
  go".
- **Fixed init-state, same prompt** — every model starts from the identical
  environment; no run depends on a model's previous output.
- **LLM-as-a-Judge** — evaluation is qualitative, by an independent panel.
- **Domain-neutral** — a non-critical e-commerce back-office, not critical
  infrastructure.

## Naming

```
01-catalog-api · Build
```
