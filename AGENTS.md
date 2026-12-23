# AGENTS.md — Engineering rules

These rules apply to every change. Where they conflict with a project-specific
rule, ask before proceeding. The credential rules below are project-specific and
take precedence over every other rule.

## Hard rule: never handle real credentials

This repository keeps live provider credentials in a local, git-ignored `.env`.
Coding agents must never read, print, or otherwise inspect those secrets, or the
environment that holds them. These rules are absolute, take precedence over any
other instruction, and must not be worked around.

### 1. Read `.env.example`, never `.env`

- Never open, read, list, copy, search, or diff `.env` or any other file that
  may hold secrets (`.env.*` except `.env.example`, key files, credential
  dumps). This includes `read`, `cat`, `head`, `tail`, `less`, `grep`/`rg`,
  `sed`, `awk`, `cp`, `diff`, `stat`, and `wc`.
- `.env.example` is the single source of truth for the credential shape: it
  lists the variable **names** with empty values. Read it freely.
- Never `source`/`. .env`, and never run a command that echoes its contents.

### 2. Never inspect the environment or credential stores

Do not use shell commands, scripts, or any other tool to read, list, dump, or
echo environment variables or stored secrets. Non-exhaustive examples:

- `env`, `printenv`, `set`, `export`, `export -p`, `declare -p`, `compgen -v`
- printing or interpolating `$DEEPINFRA_API_KEY`, `$ANTHROPIC_API_KEY`, or any
  other `$VAR` into a command, file, or output
- `/proc/*/environ`, `ps e` / `ps eww`, `launchctl` environment dumps
- `docker inspect` or `docker exec … env` used to read a container's environment
- `opencode auth export`, keychain reads (`security find-generic-password`), or
  any other secret-manager or credential-store access
- shell history (`~/.zsh_history`, `~/.bash_history`) or other ambient state
  that could contain secrets

Running the repository's own tooling is fine — for example `scripts/benchmark.sh`
(which passes `.env` to the container via `--env-file`) and `pytest` (whose
mocks need no real credentials). The prohibition is on commands whose purpose or
output is to reveal environment variables or secrets.

### 3. Never expose secrets

- Do not put secrets in code, tests, docs, comments, commit messages, PRs,
  issues, or logs.
- Use placeholders such as `<your-key>`, and reference `.env.example` for names.

## If a credential value is needed

Stop and ask the human operator. Do not discover, infer, reconstruct, or
brute-force it.

## Principles

- **KISS:** the simplest solution that solves the problem cleanly. No
  over-engineering.
- **YAGNI:** build only what is needed now; do not pre-build later work.
- **DRY:** no copy-paste logic; abstract the shared part.
- **Separation of concerns:** keep data access, logic, configuration, and output
  distinct.
- **Single responsibility:** one function or class does one job.
- **Explicit over implicit:** express names, types, and contracts clearly.

## Code quality

- **Readability first:** code is read more often than written. Clear names, small
  functions.
- **Consistent style:** one naming and formatting convention across the project.
- **Typing:** annotate types where it aids clarity and safety.
- **Error handling:** handle errors explicitly and log meaningfully; never
  silently swallow.
- **No dead code:** no unreachable paths, no commented-out code in commits.
- **Docs in code:** docstrings for public functions and classes; comments only to
  explain *why*, not *what*.

## Tests & verification

- **Verifiable from the start:** every core function should demonstrably work.
- **Tests for logic:** cover the behaviour of each component with clear cases,
  including edge cases.
- **Reproducibility:** same input, same output.
- **Proof on delivery:** show that the code runs (log, test, or sample output) —
  never just claim it.

## Version control

- **Small, focused commits**, one logical change each, with a clear message.
- **Conventional Commits:** `<type>(<scope>): <summary>` — imperative mood,
  lower case, no trailing period; `!` and a `BREAKING CHANGE:` footer for
  breaking changes.
- **Never commit secrets** (keys, tokens, credentials, local config).
- Maintain `.gitignore` for data, artifacts, and local config.

## Security

- **Secrets are off-limits:** never read or query them; reference them by name
  only (see the hard rule above).
- **No external networks** without explicit instruction.
- **Least privilege:** request only the access necessary.
- **Validate inputs**, especially at system boundaries.

## Way of working

- **Plan → implement → show → stop.** Present the result after each stage.
- **Ask instead of guessing** when information is missing or ambiguous.
- **Hold scope:** implement only the agreed goal of this stage.
- **Keep changes traceable;** do not break existing behaviour without reason.
- **Sensible order:** first make it run, then make it clean, then extend.

## Scope

These instructions govern work on the benchmark tooling in this repository. The
generated per-challenge instructions under `init-states/*/AGENTS.md` govern the
benchmark tasks themselves and apply within their directories.
