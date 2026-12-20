"""Tests for scripts/render_stream.py.

The renderer is pure stdin -> stdout, so the tests drive the ``Renderer``
directly with hand-built events (mirroring the real ``opencode run --format
json`` schema) and check the rendered transcript. Colour is disabled, so the
assertions are on plain text.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import render_stream as rs  # noqa: E402


def render(events, width=80, max_lines=20, show_reasoning=True):
    out = io.StringIO()
    renderer = rs.Renderer(out, rs.Palette(False), width, max_lines, show_reasoning=show_reasoning)
    for event in events:
        renderer.handle(event)
    renderer.finish()
    return out.getvalue()


def text_event(text):
    return {"type": "text", "part": {"type": "text", "text": text}}


def tool_event(tool, **state):
    return {"type": "tool_use", "part": {"type": "tool", "tool": tool, "state": state}}


def step_start():
    return {"type": "step_start", "part": {"type": "step-start"}}


def step_finish(**part):
    return {"type": "step_finish", "part": {"type": "step-finish", **part}}


# --------------------------------------------------------------------------- text


def test_text_event_is_rendered_with_gutter():
    out = render([step_start(), text_event("Building the project now.")])
    assert "step 1" in out
    assert "Building the project now." in out
    assert "│" in out


def test_markdown_headings_bullets_and_inline():
    out = render([text_event("# Plan\n- set up uv\n- inspect `schema.sql` and **verify**")])
    assert "Plan" in out and "# Plan" not in out
    assert "• set up uv" in out
    assert "schema.sql" in out and "`schema.sql`" not in out
    assert "verify" in out and "**verify**" not in out


def test_text_wraps_to_width():
    out = render([text_event("word " * 40)], width=40)
    for line in out.splitlines():
        # Gutter is 4 chars; allow a little slack for the ellipsis-free wrap.
        assert len(line) <= 44, line


# --------------------------------------------------------------------------- tools


def test_tool_renders_name_summary_and_output():
    out = render([tool_event("shell", status="completed", input={"command": "ls -la"},
                             output="file-a\nfile-b\n")])
    assert "shell" in out
    assert "ls -la" in out
    assert "file-a" in out and "file-b" in out


def test_tool_output_is_truncated():
    output = "\n".join(f"line {i}" for i in range(30))
    out = render([tool_event("shell", status="completed", input={"command": "x"}, output=output)],
                 max_lines=5)
    assert "line 4" in out
    assert "line 5" not in out
    assert "(+25 more lines)" in out


def test_tool_shows_nonzero_exit_and_duration():
    out = render([tool_event("shell", status="error", input={"command": "false"},
                             output="boom", metadata={"metadata": {"exit": 2}},
                             time={"start": 1000, "end": 3500})])
    assert "exit 2" in out
    assert "2.5s" in out


def test_edit_tool_summary_uses_file_path():
    out = render([tool_event("edit", status="completed",
                             input={"filePath": "app/main.py", "oldString": "a", "newString": "b"},
                             output="")])
    assert "edit" in out
    assert "app/main.py" in out


# --------------------------------------------------------------------------- steps / totals


def test_step_finish_reports_tokens_and_cost():
    out = render([step_start(), text_event("hi"),
                  step_finish(reason="stop", cost=0.0123,
                              tokens={"input": 12000, "output": 340, "reasoning": 1500})])
    assert "12.0k" in out
    assert "$0.0123" in out
    assert "1.5k" in out  # reasoning
    # Footer tally.
    assert "1 step" in out
    assert "$0.0123" in out


def test_reasoning_can_be_hidden():
    event = {"type": "text", "part": {"type": "reasoning", "text": "secret chain of thought"}}
    assert "secret chain" in render([event])
    assert "secret chain" not in render([event], show_reasoning=False)


# --------------------------------------------------------------------------- robustness


def test_unknown_event_is_compacted():
    out = render([{"type": "weird", "part": {"type": "mystery"}}])
    assert "mystery" in out


def test_error_event_shows_provider_message():
    out = render([{"type": "error", "error": {
        "type": "provider.no-route",
        "message": "Model unavailable: example/some-model",
    }}])
    assert "provider.no-route" in out
    assert "Model unavailable: example/some-model" in out


def test_non_json_line_passes_through_via_main(monkeypatch, capsys, tmp_path):
    stream = "\n".join([
        "a plain server log line",
        json.dumps(text_event("hello")),
    ]) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(stream))
    assert rs.main(["--no-color", "--width", "60", "--trace", str(tmp_path / "t.jsonl")]) == 0
    captured = capsys.readouterr().out
    assert "a plain server log line" in captured
    assert "hello" in captured


def test_main_handles_full_tool_output(monkeypatch, capsys, tmp_path):
    event = tool_event("shell", status="completed", input={"command": "seq"},
                       output="\n".join(f"n{i}" for i in range(40)))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event) + "\n"))
    assert rs.main(["--no-color", "--full", "--trace", str(tmp_path / "t.jsonl")]) == 0
    captured = capsys.readouterr().out
    assert "n39" in captured


def test_trace_is_written_as_the_stream_runs(monkeypatch, capsys, tmp_path):
    stream = "\n".join([
        "a plain log line",
        json.dumps(text_event("hi")),
        json.dumps(tool_event("shell", status="completed", input={"command": "ls"}, output="out")),
    ]) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(stream))
    trace = tmp_path / "trace.jsonl"
    assert rs.main(["--no-color", "--trace", str(trace)]) == 0
    lines = [json.loads(line) for line in trace.read_text().splitlines()]
    assert lines[0] == {"type": "log", "text": "a plain log line"}
    assert lines[1] == {"ts": None, "type": "message", "text": "hi"}
    assert lines[2]["type"] == "tool" and lines[2]["input"] == {"command": "ls"}


def test_label_appears_once_per_block(monkeypatch, capsys, tmp_path):
    # One message spanning two lines, then a tool call spanning several lines.
    stream = "\n".join([
        json.dumps(text_event("alpha\nbeta")),
        json.dumps(tool_event("shell", status="completed", input={"command": "ls"}, output="out-a\nout-b")),
    ]) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(stream))
    assert rs.main(["--no-color", "--width", "70", "--label", "judge", "--trace", str(tmp_path / "t.jsonl")]) == 0
    lines = capsys.readouterr().out.splitlines()

    assert lines[0].startswith("[judge] ") and "alpha" in lines[0]
    # The second line of the same block is indented, not re-labelled.
    assert not lines[1].startswith("[judge] ")
    assert lines[1].startswith(" " * len("[judge] "))
    assert "beta" in lines[1]


def test_label_skips_greyed_blocks(monkeypatch, capsys, tmp_path):
    stream = "\n".join([
        json.dumps(step_start()),
        json.dumps(text_event("hello")),
        json.dumps(step_finish(reason="stop", tokens={"input": 1, "output": 1})),
    ]) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(stream))
    assert rs.main(["--no-color", "--width", "70", "--label", "judge", "--trace", str(tmp_path / "t.jsonl")]) == 0
    lines = [l for l in capsys.readouterr().out.splitlines() if l.strip()]
    labelled = [l for l in lines if l.startswith("[judge] ")]
    # Only the message is labelled; the greyed step rule and summary are not.
    assert len(labelled) == 1
    assert "hello" in labelled[0]


# --------------------------------------------------------------------------- helpers


def test_human_tokens_and_ms():
    assert rs.human_tokens(0) == "0"
    assert rs.human_tokens(999) == "999"
    assert rs.human_tokens(1500) == "1.5k"
    assert rs.human_tokens(2_400_000) == "2.4M"
    assert rs.human_ms(500) == "500ms"
    assert rs.human_ms(2500) == "2.5s"
    assert rs.human_ms(65_000) == "1m05s"
    assert rs.human_ms(None) == ""


def test_sanitize_strips_ansi_and_control_chars():
    assert rs.sanitize("\x1b[31mred\x1b[0m\r\n") == "red\n"
