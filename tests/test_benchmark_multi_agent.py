"""Tests for the static multi-agent harness in scripts/benchmark_multi_agent.sh.

The script is exercised against a mocked ``docker`` binary, so no model calls,
containers or real sessions happen. The tests cover the CLI-compatible result
layout, the orchestrator/subagent docker invocations, the per-stage overlays,
and the agent definitions (roles, modes, model inheritance).
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCHMARK = REPO_ROOT / "scripts" / "benchmark.sh"
MULTI_AGENT = REPO_ROOT / "scripts" / "benchmark_multi_agent.sh"
COMMANDS = REPO_ROOT / ".opencode" / "commands"
MULTI_AGENT_OVERLAY = REPO_ROOT / ".opencode" / "multi-agent"
CHALLENGE = "01-catalog-api"
ROLES = ("orchestrator", "planner", "developer", "tester", "reviewer")
SUBAGENTS = ("planner", "developer", "tester", "reviewer")

EXPECTED_METRIC_KEYS = {
    "task",
    "run",
    "implement_model",
    "judge_models",
    "judge_score",
    "judge_score_min",
    "judge_score_max",
    "judge_scores",
    "implement_seconds",
    "judge_seconds",
    "implement_time",
    "judge_time",
    "implement_steps",
    "implement_tool_calls",
    "implement_attempts",
    "implement_attempt_seconds",
    "implement_peak_ram_mb",
    "implement_cost_usd",
    "judge_cost_usd",
    "finished_at",
}


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def env(tmp_path: Path) -> dict:
    """A throwaway repository layout plus a mock opencode/docker environment."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / ".opencode" / "commands").mkdir(parents=True)
    (repo / ".opencode" / "agents").mkdir(parents=True)
    init = repo / "init-states" / CHALLENGE
    init.mkdir(parents=True)
    (repo / CHALLENGE / "task").mkdir(parents=True)

    shutil.copy(BENCHMARK, repo / "scripts" / "benchmark.sh")
    shutil.copy(MULTI_AGENT, repo / "scripts" / "benchmark_multi_agent.sh")
    shutil.copy(REPO_ROOT / "scripts" / "render_stream.py", repo / "scripts")
    shutil.copy(REPO_ROOT / "scripts" / "condense_stream.py", repo / "scripts")
    shutil.copy(COMMANDS / "implement.md", repo / ".opencode" / "commands")
    shutil.copy(COMMANDS / f"judge-{CHALLENGE}.md", repo / ".opencode" / "commands")
    shutil.copy(REPO_ROOT / ".opencode" / "agents" / "judge.md", repo / ".opencode" / "agents")
    shutil.copytree(MULTI_AGENT_OVERLAY, repo / ".opencode" / "multi-agent")
    (init / "task.md").write_text("task\n")
    (init / "AGENTS.md").write_text("agents\n")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "log"
    snap = tmp_path / "snap"
    snap.mkdir()

    return {"repo": repo, "bin": bin_dir, "log": log, "snap": snap, "tmp": tmp_path}


def _mock_docker(env: dict, score: float = 70.0) -> str:
    """Mock docker: logs args, snapshots each stage's overlay, writes verdicts."""
    return (
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        'taskdir=""; agent=""; prev=""\n'
        'for a in "$@"; do\n'
        '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
        '  [ "$prev" = "--agent" ] && agent="$a"\n'
        '  prev="$a"\n'
        'done\n'
        'for a in "$@"; do\n'
        '  case "$a" in\n'
        '    *:/workspace/.opencode:ro)\n'
        '      if [ -n "$agent" ]; then\n'
        f'        rm -rf "{env["snap"]}/$agent"\n'
        f'        cp -a "${{a%:/workspace/.opencode:ro}}" "{env["snap"]}/$agent"\n'
        '      fi ;;\n'
        '  esac\n'
        'done\n'
        f'if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: {score}\\n\' > "$taskdir/JUDGE.md"; fi\n'
        'printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        'printf \'{"type":"tool","part":{"type":"tool","tool":"shell","state":{"status":"completed"}}}\\n\'\n'
        'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.42}}\\n\'\n'
        "exit 0\n"
    )


def run_multi_agent(env: dict, *args: str,
                    extra_env: dict | None = None) -> subprocess.CompletedProcess:
    environ = dict(os.environ)
    environ["PATH"] = f"{env['bin']}:{environ['PATH']}"
    environ["IMPLEMENT_RETRY_DELAY"] = "0"
    # Host credentials and DB settings must not leak into the run; a test
    # injects exactly what it wants through extra_env.
    environ.pop("DEEPINFRA_API_KEY", None)
    environ.pop("ANTHROPIC_API_KEY", None)
    for key in ("DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_CONTAINER"):
        environ.pop(key, None)
    environ.update(extra_env or {})
    return subprocess.run(
        ["bash", str(env["repo"] / "scripts" / "benchmark_multi_agent.sh"), *args],
        capture_output=True, text=True, env=environ, stdin=subprocess.DEVNULL,
    )


# Docker-argument preamble: resolve the task dir and agent from the args.
_DOCKER_ARGS = (
    'taskdir=""; agent=""; prev=""\n'
    'for a in "$@"; do\n'
    '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
    '  [ "$prev" = "--agent" ] && agent="$a"\n'
    '  prev="$a"\n'
    'done\n'
)


def _frontmatter(path: Path) -> str:
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    _, frontmatter, _ = text.split("---", 2)
    return frontmatter


# --------------------------------------------------------------------------- script


def test_multi_agent_script_exists_and_is_executable() -> None:
    assert MULTI_AGENT.is_file()
    assert os.access(MULTI_AGENT, os.X_OK)


# --------------------------------------------------------------------------- results


def test_multi_agent_run_writes_separate_results(env: dict) -> None:
    _write_exec(env["bin"] / "docker", _mock_docker(env))
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert set(metrics) == EXPECTED_METRIC_KEYS
    assert metrics["implement_model"] == "ollama/m1"
    assert metrics["judge_score"] == 70.0
    assert [j["score"] for j in metrics["judge_scores"]] == [70.0, 70.0]
    assert metrics["implement_cost_usd"] == 0.42
    assert metrics["judge_cost_usd"] == 0.84
    assert metrics["implement_attempts"] == 1

    for name in ("metrics.json", "JUDGE-1.md", "JUDGE-2.md", "implementer.jsonl",
                 "judge-1.jsonl", "judge-2.jsonl", "attempts.log"):
        assert (run_dir / name).is_file(), name

    # Single-agent results are untouched: nothing is written to results/.
    assert not (env["repo"] / CHALLENGE / "results").exists()


# --------------------------------------------------------------------------- invocation


def test_docker_uses_orchestrator_and_passed_model(env: dict) -> None:
    _write_exec(env["bin"] / "docker", _mock_docker(env))
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr

    runs = [line for line in env["log"].read_text().splitlines()
            if line.startswith("docker run ")]
    # One implementer + the unchanged two-judge panel.
    assert len(runs) == 3

    implementer = [line for line in runs if "--agent orchestrator" in line]
    assert len(implementer) == 1
    assert "--model ollama/m1" in implementer[0]
    assert "--agent build" not in env["log"].read_text()

    judges = [line for line in runs if "--agent judge" in line]
    assert len(judges) == 2
    assert any("--model deepinfra/zai-org/GLM-5.3#high" in line for line in judges)
    assert any("--model deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1214#high" in line
               for line in judges)


# --------------------------------------------------------------------------- background wait


def test_subagent_background_wait_is_not_stopped(env: dict) -> None:
    """Waiting on a subagent is normal work; the watcher must not stop the container."""
    flag = env["tmp"] / "stopped"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        f'flag="{flag}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  stop) touch "$flag"; exit 0 ;;\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    printf \'{"type":"background_wait","jobs":[{"id":"ses_1","kind":"subagent","title":"Plan"}]}\\n\'\n'
        '    for _ in {1..30}; do [ -f "$flag" ] && exit 143; sleep 0.1; done\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    assert "docker stop" not in env["log"].read_text()

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["implement_attempts"] == 1
    assert not (run_dir / "implementer.failure.log").exists()
    trace = [json.loads(line) for line in (run_dir / "implementer.jsonl").read_text().splitlines()]
    # The session resumed after the subagent wait and completed its turn.
    assert sum(1 for event in trace if event["type"] == "step_finish") == 2
    assert trace[-1]["type"] == "step_finish"


def test_shell_background_wait_is_still_stopped(env: dict) -> None:
    """A leftover shell job is still a hang and is stopped after the grace period."""
    flag = env["tmp"] / "stopped"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        f'flag="{flag}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  stop) touch "$flag"; exit 0 ;;\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    printf \'{"type":"background_wait","jobs":[{"id":"j","kind":"shell","title":"server"}]}\\n\'\n'
        '    for _ in {1..50}; do [ -f "$flag" ] && exit 143; sleep 0.1; done\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    assert "docker stop" in env["log"].read_text()

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["implement_attempts"] == 1
    assert "completed then exited" in (run_dir / "attempts.log").read_text()


def test_subagent_wait_cut_off_is_not_salvaged_and_is_retried(env: dict) -> None:
    """A trace cut off while waiting on a subagent is a failed attempt, not a salvage."""
    counter = env["tmp"] / "impl-attempts"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        f'    n=$(cat "{counter}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{counter}"\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    if [ "$n" -eq 1 ]; then\n'
        '      printf \'{"type":"background_wait","jobs":[{"id":"ses_1","kind":"subagent","title":"Plan"}]}\\n\'\n'
        '      exit 143\n'
        '    fi\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    attempts = (run_dir / "attempts.log").read_text()
    assert "attempt 1: failed" in attempts
    assert "attempt 2: ok" in attempts
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["implement_attempts"] == 2


def test_error_after_subagent_wait_is_not_salvaged_and_is_retried(env: dict) -> None:
    """An error after a subagent wait does not resume the session; the attempt failed."""
    counter = env["tmp"] / "impl-attempts"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        f'    n=$(cat "{counter}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{counter}"\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    if [ "$n" -eq 1 ]; then\n'
        '      printf \'{"type":"background_wait","jobs":[{"id":"ses_1","kind":"subagent","title":"Plan"}]}\\n\'\n'
        '      printf \'{"type":"error","error":{"type":"provider.rate-limit","message":"busy"}}\\n\'\n'
        '      exit 1\n'
        '    fi\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    attempts = (run_dir / "attempts.log").read_text()
    assert "attempt 1: failed" in attempts
    assert "attempt 2: ok" in attempts
    assert json.loads((run_dir / "metrics.json").read_text())["implement_attempts"] == 2


def test_mixed_jobs_stop_and_cut_off_trace_is_not_salvaged(env: dict) -> None:
    """Mixed subagent+shell jobs are a hang for the watcher and still a pending subagent."""
    flag = env["tmp"] / "stopped"
    counter = env["tmp"] / "impl-attempts"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        f'flag="{flag}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  stop) touch "$flag"; exit 0 ;;\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        f'    n=$(cat "{counter}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{counter}"\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    if [ "$n" -eq 1 ]; then\n'
        '      printf \'{"type":"background_wait","jobs":[{"id":"ses_1","kind":"subagent","title":"Plan"},{"id":"j","kind":"shell","title":"server"}]}\\n\'\n'
        '      for _ in {1..50}; do [ -f "$flag" ] && exit 143; sleep 0.1; done\n'
        '      exit 0\n'
        '    fi\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    assert "docker stop" in env["log"].read_text()

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    attempts = (run_dir / "attempts.log").read_text()
    assert "attempt 1: failed" in attempts
    assert "attempt 2: ok" in attempts
    assert json.loads((run_dir / "metrics.json").read_text())["implement_attempts"] == 2


def test_echoed_background_wait_does_not_trigger_stop(env: dict) -> None:
    """A tool output echoing a shell background_wait must not stop a subagent wait."""
    flag = env["tmp"] / "stopped"
    echo_event = json.dumps({
        "type": "tool",
        "part": {"type": "tool", "tool": "shell", "state": {
            "status": "completed", "input": {"command": "echo"},
            "output": '{"type":"background_wait","jobs":[{"kind":"shell"}]}'}}})
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        f'flag="{flag}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  stop) touch "$flag"; exit 0 ;;\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    printf \'{"type":"background_wait","jobs":[{"id":"ses_1","kind":"subagent","title":"Plan"}]}\\n\'\n'
        f"    printf '%s\\n' '{echo_event}'\n"
        '    for _ in {1..30}; do [ -f "$flag" ] && exit 143; sleep 0.1; done\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    assert "docker stop" not in env["log"].read_text()

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["implement_attempts"] == 1
    trace = [json.loads(line) for line in (run_dir / "implementer.jsonl").read_text().splitlines()]
    assert sum(1 for event in trace if event["type"] == "step_finish") == 2
    assert trace[-1]["type"] == "step_finish"


def test_echoed_background_wait_does_not_count_as_wait(env: dict) -> None:
    """An echoed background_wait in tool output does not block salvage as a pending wait."""
    echo_event = json.dumps({
        "type": "tool",
        "part": {"type": "tool", "tool": "shell", "state": {
            "status": "completed", "input": {"command": "echo"},
            "output": '{"type":"background_wait","jobs":[{"kind":"subagent"}]}'}}})
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        + _DOCKER_ARGS +
        'case "$1" in\n'
        '  run)\n'
        '    if [ "$agent" = "judge" ]; then\n'
        '      printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"\n'
        '      printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '      exit 0\n'
        '    fi\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        f"    printf '%s\\n' '{echo_event}'\n"
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        '    exit 143 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                        extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    assert "docker stop" not in env["log"].read_text()

    run_dir = env["repo"] / CHALLENGE / "results-multi-agent" / "m1" / "run-1"
    attempts = (run_dir / "attempts.log").read_text()
    assert "attempt 1: completed then exited" in attempts
    assert json.loads((run_dir / "metrics.json").read_text())["implement_attempts"] == 1


# --------------------------------------------------------------------------- overlays


def test_implementer_overlay_has_roles_and_judge_overlay_only_judge(env: dict) -> None:
    _write_exec(env["bin"] / "docker", _mock_docker(env))
    r = run_multi_agent(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr

    impl_agents = env["snap"] / "orchestrator" / "agents"
    assert sorted(p.name for p in impl_agents.glob("*.md")) == [
        f"{role}.md" for role in sorted(ROLES)
    ]
    assert not (impl_agents / "judge.md").exists()

    judge_agents = env["snap"] / "judge" / "agents"
    assert sorted(p.name for p in judge_agents.glob("*.md")) == ["judge.md"]
    for role in ROLES:
        assert not (judge_agents / f"{role}.md").exists()


# --------------------------------------------------------------------------- agent files


def test_subagents_inherit_model_and_have_expected_modes() -> None:
    agents_dir = MULTI_AGENT_OVERLAY / "agents"

    orchestrator = _frontmatter(agents_dir / "orchestrator.md")
    assert "mode: primary" in orchestrator
    assert "model:" not in orchestrator
    assert "action: subagent" in orchestrator
    # The orchestrator coordinates and delegates: no edits, no shell bypass, and
    # no execute (Code Mode) runtime.
    assert '- action: shell\n    resource: "*"\n    effect: deny' in orchestrator
    assert '- action: execute\n    resource: "*"\n    effect: deny' in orchestrator
    for role in SUBAGENTS:
        assert f"resource: {role}" in orchestrator
    # It must end its turn after launching a background subagent instead of polling.
    orchestrator_body = " ".join((agents_dir / "orchestrator.md").read_text().split())
    assert "end your turn" in orchestrator_body

    for role in SUBAGENTS:
        frontmatter = _frontmatter(agents_dir / f"{role}.md")
        assert "mode: subagent" in frontmatter, role
        # No model configured: the subagent inherits the CLI model.
        assert "model:" not in frontmatter, role
        assert "description:" in frontmatter, role
