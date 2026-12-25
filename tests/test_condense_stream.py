"""Tests for scripts/condense_stream.py."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import condense_stream as cs  # noqa: E402


def test_message_keeps_only_ts_kind_and_text():
    event = {"type": "text", "timestamp": 123, "sessionID": "ses_x",
             "part": {"id": "prt_x", "sessionID": "ses_x", "messageID": "msg_x",
                      "type": "text", "text": "hello"}}
    assert cs.condense(event) == {"ts": 123, "type": "message", "text": "hello"}


def test_tool_keeps_name_arguments_and_output():
    event = {"type": "tool_use", "timestamp": 5,
             "part": {"type": "tool", "tool": "shell", "state": {
                 "status": "completed", "input": {"command": "ls"},
                 "output": "a\nb", "metadata": {"metadata": {"exit": 0}}}}}
    out = cs.condense(event)
    assert out == {"ts": 5, "type": "tool", "tool": "shell",
                   "input": {"command": "ls"}, "output": "a\nb", "status": "completed"}
    assert "metadata" not in out


def test_tool_keeps_its_wall_clock_time():
    event = {"type": "tool_use", "timestamp": 5,
             "part": {"type": "tool", "tool": "shell", "state": {
                 "status": "completed", "input": {"command": "ls"}, "output": "a",
                 "time": {"start": 1000, "end": 17500}}}}
    assert cs.condense(event)["time"] == {"start": 1000, "end": 17500}


def test_tool_without_time_omits_it():
    event = {"type": "tool_use", "timestamp": 5,
             "part": {"type": "tool", "tool": "read", "state": {
                 "status": "completed", "input": {}, "output": "a"}}}
    assert "time" not in cs.condense(event)


def test_step_finish_keeps_reason_tokens_and_cost():
    event = {"type": "step_finish", "timestamp": 9, "part": {
        "type": "step-finish", "reason": "stop", "cost": 0.5,
        "tokens": {"input": 10, "output": 2, "reasoning": 1, "cache": {"read": 0, "write": 0}}}}
    assert cs.condense(event) == {
        "ts": 9, "type": "step_finish", "reason": "stop",
        "tokens": {"input": 10, "output": 2, "reasoning": 1}, "cost": 0.5}


def test_step_start_error_and_unknown():
    assert cs.condense({"type": "step_start", "timestamp": 1, "part": {"type": "step-start"}}) == {
        "ts": 1, "type": "step_start"}
    err = cs.condense({"type": "error", "timestamp": 2,
                       "error": {"type": "provider.no-route", "message": "x"}})
    assert err == {"ts": 2, "type": "error",
                   "error": {"type": "provider.no-route", "message": "x"}}
    assert cs.condense({"type": "weird", "part": {"type": "mystery"}}) == {"ts": None, "type": "mystery"}


def test_background_wait_keeps_job_kind_and_title_and_drops_id():
    event = {"type": "background_wait", "timestamp": 7,
             "jobs": [{"id": "ses_abc", "kind": "subagent", "title": "Plan the work"}]}
    assert cs.condense(event) == {
        "ts": 7, "type": "background_wait",
        "jobs": [{"kind": "subagent", "title": "Plan the work"}]}


def test_main_condenses_stream_and_keeps_non_json(monkeypatch, capsys):
    stream = "\n".join([
        "a plain log line",
        json.dumps({"type": "text", "timestamp": 1, "part": {"type": "text", "text": "hi"}}),
    ]) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(stream))
    assert cs.main() == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == {"type": "log", "text": "a plain log line"}
    assert lines[1] == {"ts": 1, "type": "message", "text": "hi"}
