"""Tests for the container isolation in scripts/benchmark.sh.

The benchmark script is exercised against a mocked ``docker`` binary, so no
model calls, containers or real sessions happen. The tests cover the container
invocation (mounts, streaming, cost capture), the two-judge panel, and that each
stage only sees its own agent definitions.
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
COMMANDS = REPO_ROOT / ".opencode" / "commands"
CHALLENGE = "01-catalog-api"


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


# Common mock-docker preamble: resolve the task dir and agent from the args, so
# the judge stage can write a verdict (as the real judge does).
_MOCK_HEADER = (
    'taskdir=""; agent=""; prev=""\n'
    'for a in "$@"; do\n'
    '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
    '  [ "$prev" = "--agent" ] && agent="$a"\n'
    '  prev="$a"\n'
    'done\n'
    'if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"; fi\n'
)


@pytest.fixture
def env(tmp_path: Path) -> dict:
    """A throwaway repository layout plus a mock opencode binary."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / ".opencode" / "commands").mkdir(parents=True)
    (repo / ".opencode" / "agents").mkdir(parents=True)
    init = repo / "init-states" / CHALLENGE
    init.mkdir(parents=True)
    (repo / CHALLENGE / "task").mkdir(parents=True)

    shutil.copy(BENCHMARK, repo / "scripts" / "benchmark.sh")
    shutil.copy(REPO_ROOT / "scripts" / "render_stream.py", repo / "scripts")
    shutil.copy(REPO_ROOT / "scripts" / "condense_stream.py", repo / "scripts")
    shutil.copy(COMMANDS / "implement.md", repo / ".opencode" / "commands")
    shutil.copy(COMMANDS / f"judge-{CHALLENGE}.md", repo / ".opencode" / "commands")
    shutil.copy(REPO_ROOT / ".opencode" / "agents" / "judge.md", repo / ".opencode" / "agents")
    (init / "task.md").write_text("task\n")
    (init / "AGENTS.md").write_text("agents\n")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "log"

    # Mock opencode: used only by the no-container path. Writes a verdict so the
    # run can complete.
    _write_exec(bin_dir / "opencode", f"""#!/usr/bin/env bash
printf '%s\\n' "opencode $*" >> "{log}"
case "$1" in
  run)
    agent=""; shift
    while [[ $# -gt 0 ]]; do case "$1" in
      --agent) agent="$2"; shift 2;; --model) shift 2;; --auto) shift;; *) shift;; esac; done
    if [[ "$agent" == "judge" ]]; then printf 'FINAL_SCORE: 70\\n' > JUDGE.md; fi ;;
  session) echo '[{{"id":"s"}}]' ;;
  api) echo '{{"data":{{"cost":0}}}}' ;;
esac
exit 0
""")

    return {"repo": repo, "bin": bin_dir, "log": log, "tmp": tmp_path}


def run_benchmark(env: dict, *args: str,
                  extra_env: dict | None = None) -> subprocess.CompletedProcess:
    environ = dict(os.environ)
    environ["PATH"] = f"{env['bin']}:{environ['PATH']}"
    environ["IMPLEMENT_RETRY_DELAY"] = "0"
    # The host's provider credentials must not leak into the run; a test injects
    # exactly the ones it wants through extra_env. Same for the DB_* variables,
    # so the defaults are deterministic.
    environ.pop("DEEPINFRA_API_KEY", None)
    environ.pop("ANTHROPIC_API_KEY", None)
    for key in ("DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_CONTAINER"):
        environ.pop(key, None)
    environ.update(extra_env or {})
    return subprocess.run(
        ["bash", str(env["repo"] / "scripts" / "benchmark.sh"), *args],
        capture_output=True, text=True, env=environ, stdin=subprocess.DEVNULL,
    )


# --------------------------------------------------------------------------- container


def test_container_mode_invokes_docker(env: dict) -> None:
    (env["repo"] / ".env").write_text("DEEPINFRA_API_KEY=sk-from-envfile\n")
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        'envfile=""; taskdir=""; agent=""; prev=""\n'
        'for a in "$@"; do\n'
        '  [ "$prev" = "--env-file" ] && envfile="$a"\n'
        '  [ "$prev" = "--agent" ] && agent="$a"\n'
        '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
        '  prev="$a"\n'
        'done\n'
        f'[ -n "$envfile" ] && cat "$envfile" >> "{env["log"]}"\n'
        'if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"; fi\n'
        'printf \'{"type":"step-start","part":{"type":"step-start"}}\\n\'\n'
        'printf \'{"type":"tool","part":{"type":"tool","tool":"shell","state":{"status":"completed"}}}\\n\'\n'
        'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.42}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr
    assert "Isolation: container" in r.stdout
    log = env["log"].read_text()
    assert "docker run --rm" in log
    assert ":/workspace" in log
    assert "/workspace/.opencode:ro" in log
    assert "DB_HOST=host.docker.internal" in log
    assert "opencode models" in log  # provider warm-up
    assert "opencode run --format json" in log
    assert "--title agentic-coding-benchmark" in log
    assert "--model ollama/m1 --agent build" in log
    # Each stage is bounded by a wall-clock timeout, and named so a hang can be
    # stopped.
    assert "-e STAGE_TIMEOUT=" in log
    assert 'timeout "$STAGE_TIMEOUT" opencode run' in log
    assert "--name opencode-bench-" in log
    # The database connection is passed to the container.
    assert "-e DB_NAME=ecommerce_db" in log
    assert "-e DB_USER=benchmark" in log
    assert "-e DB_PASSWORD=benchmark" in log
    # Credentials are passed with `docker --env-file` (not as `-e` values)...
    assert f"--env-file {env['repo'] / '.env'}" in log
    assert "DEEPINFRA_API_KEY=sk-from-envfile" in log
    # ...and the host's OpenCode data directory (its SQLite DB, which holds the
    # host's credentials and sessions) is never mounted into the container.
    assert str(Path.home() / ".local" / "share" / "opencode") not in log
    # The JSON stream is rendered for the terminal, not shown verbatim.
    assert '"type":"step-finish"' not in r.stdout
    assert "$0.4200" in r.stdout
    # Cost is summed from the captured JSON, not read from the session.
    metrics = json.loads((env["repo"] / CHALLENGE / "results" / "m1" / "run-1" / "metrics.json").read_text())
    assert metrics["implement_cost_usd"] == 0.42
    assert metrics["judge_cost_usd"] == 0.84  # two judges
    # The judge panel ran twice and its scores were aggregated.
    assert metrics["judge_score"] == 70.0
    assert [j["score"] for j in metrics["judge_scores"]] == [70.0, 70.0]
    # Per-judge cost and the implementer's effort are captured too.
    assert [j["cost_usd"] for j in metrics["judge_scores"]] == [0.42, 0.42]
    assert metrics["implement_steps"] == 1
    assert metrics["implement_tool_calls"] == 1
    # Retry and footprint instrumentation: one attempt, one attempt duration and
    # a peak-RAM reading are recorded.
    assert metrics["implement_attempts"] == 1
    assert len(metrics["implement_attempt_seconds"]) == 1
    assert isinstance(metrics["implement_peak_ram_mb"], int)
    # Each stage's condensed trace is kept alongside the metrics.
    run_dir = env["repo"] / CHALLENGE / "results" / "m1" / "run-1"
    for stage in ("implementer", "judge-1", "judge-2"):
        trace = [json.loads(line) for line in (run_dir / f"{stage}.jsonl").read_text().splitlines()]
        assert trace and trace[-1]["type"] == "step_finish"
        assert trace[-1]["cost"] == 0.42


def test_missing_task_dir_is_created(env: dict) -> None:
    """A fresh clone has no task directory; the harness must create it."""
    task_dir = env["repo"] / CHALLENGE / "task"
    shutil.rmtree(task_dir)
    assert not task_dir.exists()

    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        + _MOCK_HEADER
        + 'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.0}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(task_dir), "ollama/m1")
    assert r.returncode == 0, r.stderr
    assert task_dir.is_dir()


def test_exported_credentials_reach_the_container(env: dict) -> None:
    """A credential in the shell environment (e.g. after `source .env`) is forwarded."""
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        f'printf "DEEPINFRA_API_KEY=%s\\n" "${{DEEPINFRA_API_KEY:-unset}}" >> "{env["log"]}"\n'
        + _MOCK_HEADER
        + 'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.0}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "deepinfra/m1",
                      extra_env={"DEEPINFRA_API_KEY": "sk-exported"})
    assert r.returncode == 0, r.stderr
    assert "DEEPINFRA_API_KEY=sk-exported" in env["log"].read_text()


def test_missing_credential_is_warned_about(env: dict) -> None:
    """A cloud model without a credential warns instead of failing silently."""
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        + _MOCK_HEADER
        + 'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.0}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "deepinfra/m1")
    assert r.returncode == 0, r.stderr
    assert "needs DEEPINFRA_API_KEY" in r.stderr


def test_trailing_provider_error_keeps_the_verdict(env: dict) -> None:
    """A post-completion provider error must not discard a finished run.

    Reproduces the real failure: the judge writes JUDGE.md and finishes its turn
    (step_finish reason "stop"), then OpenCode makes one more request that is rate
    limited and exits non-zero.
    """
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        'taskdir=""; agent=""; prev=""\n'
        'for a in "$@"; do\n'
        '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
        '  [ "$prev" = "--agent" ] && agent="$a"\n'
        '  prev="$a"\n'
        'done\n'
        'printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        'printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.1}}\\n\'\n'
        'if [ "$agent" = "judge" ]; then\n'
        '  printf \'FINAL_SCORE: 77.0\\n\' > "$taskdir/JUDGE.md"\n'
        'fi\n'
        'printf \'{"type":"error","error":{"type":"provider.rate-limit","message":"Model busy, retry later"}}\\n\'\n'
        "exit 1\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr
    run_dir = env["repo"] / CHALLENGE / "results" / "m1" / "run-1"
    assert (run_dir / "JUDGE-1.md").is_file()
    assert (run_dir / "JUDGE-2.md").is_file()
    assert json.loads((run_dir / "metrics.json").read_text())["judge_score"] == 77.0
    # The failed attempt's raw tail is kept so the provider error is not lost.
    assert (run_dir / "implementer.failure.log").is_file()


def test_container_config_disables_websearch(env: dict) -> None:
    """Web search is disabled in the config mounted into the container."""
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        'cfg=""; taskdir=""; agent=""; prev=""\n'
        'for a in "$@"; do\n'
        '  case "$a" in *:/root/.config/opencode/opencode.json:ro)\n'
        '    cfg="${a%:/root/.config/opencode/opencode.json:ro}";;\n'
        '  esac\n'
        '  case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
        '  [ "$prev" = "--agent" ] && agent="$a"\n'
        '  prev="$a"\n'
        'done\n'
        f'[ -n "$cfg" ] && cat "$cfg" >> "{env["log"]}"\n'
        'if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"; fi\n'
        'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.0}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr
    assert '"websearch": false' in env["log"].read_text()


def test_background_wait_hang_is_stopped(env: dict) -> None:
    """A run that blocks in background_wait is stopped once its turn is complete."""
    flag = env["tmp"] / "stopped"
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'flag="{flag}"\n'
        'case "$1" in\n'
        '  run)\n'
        '    taskdir=""; agent=""; prev=""\n'
        '    for a in "$@"; do\n'
        '      case "$a" in *:/workspace) taskdir="${a%:/workspace}";; esac\n'
        '      [ "$prev" = "--agent" ] && agent="$a"\n'
        '      prev="$a"\n'
        '    done\n'
        '    printf \'{"type":"step_start","part":{"type":"step-start"}}\\n\'\n'
        '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\'\n'
        '    printf \'{"type":"background_wait","jobs":[{"id":"j","kind":"shell"}]}\\n\'\n'
        '    if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: 88.0\\n\' > "$taskdir/JUDGE.md"; fi\n'
        '    while [ ! -f "$flag" ]; do sleep 0.2; done\n'
        '    exit 0 ;;\n'
        '  stop) touch "$flag"; exit 0 ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1",
                      extra_env={"BACKGROUND_GRACE": "1"})
    assert r.returncode == 0, r.stderr
    run_dir = env["repo"] / CHALLENGE / "results" / "m1" / "run-1"
    assert json.loads((run_dir / "metrics.json").read_text())["judge_score"] == 88.0


def test_database_is_recreated_before_each_run(env: dict) -> None:
    """Each run tears down and recreates the challenge's database container."""
    infra = env["repo"] / CHALLENGE / "infrastructure"
    infra.mkdir(parents=True)
    (infra / "docker-compose.yaml").write_text("services: {}\n")
    _write_exec(
        env["bin"] / "docker",
        "#!/usr/bin/env bash\n"
        f'printf "docker %s\\n" "$*" >> "{env["log"]}"\n'
        'case "$1" in\n'
        '  ps) printf "%s\\n" "ecommerce_postgres Up 3 seconds (healthy)" ;;\n'
        '  run)\n'
        + "".join("    " + line + "\n" for line in _MOCK_HEADER.splitlines())
        + '    printf \'{"type":"step_finish","part":{"type":"step-finish","reason":"stop","cost":0.0}}\\n\' ;;\n'
        'esac\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr
    log = env["log"].read_text()
    assert "compose -f" in log
    assert "down -v" in log
    assert "up -d" in log


def test_container_exposes_only_the_stage_opencode(env: dict) -> None:
    """Each stage mounts a different overlay: the implementer no agents, the judge only its own."""
    snap = env["tmp"] / "snap"
    snap.mkdir()
    _write_exec(
        env["bin"] / "docker",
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
        f'    *:/workspace/.opencode:ro) cp -a "${{a%:/workspace/.opencode:ro}}" "{snap}/$agent" ;;\n'
        '  esac\n'
        'done\n'
        'if [ "$agent" = "judge" ]; then printf \'FINAL_SCORE: 70.0\\n\' > "$taskdir/JUDGE.md"; fi\n'
        'printf \'{"type":"step_finish","part":{"type":"step-finish","cost":0.42}}\\n\'\n'
        "exit 0\n",
    )
    r = run_benchmark(env, "-n", "1", str(env["repo"] / CHALLENGE / "task"), "ollama/m1")
    assert r.returncode == 0, r.stderr

    # The judge overlay holds only the judge agent, never the prompts/commands.
    assert (snap / "judge" / "agents" / "judge.md").is_file()
    assert not (snap / "judge" / "commands").exists()
    # The implementer overlay holds no agent definitions at all.
    assert not (snap / "build" / "agents").exists()
