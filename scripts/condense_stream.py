#!/usr/bin/env python3
"""Condense an OpenCode ``--format json`` event stream into a compact trace.

Reads the newline-delimited events on stdin and writes one trimmed JSON object
per line to stdout, keeping only what matters for reviewing a run:

* ``ts``   - the event timestamp,
* ``type`` - the kind (``message``, ``tool``, ``reasoning``, ``step_start``,
             ``step_finish``, ``background_wait``, ``error``, ``log``),
* the content: ``text`` for messages/reasoning, or ``tool`` + ``input``
  (arguments) + ``output`` + ``time`` for tool calls, plus ``tokens``/``cost`` on
  step ends. ``time`` is the tool's own ``start``/``end`` (kept for review).
  ``background_wait`` keeps its pending jobs' ``kind`` and ``title``.

Session/part/message ids (including background job ids, which are session ids)
and the duplicated tool metadata are dropped. Non-JSON lines (server logs) are
kept verbatim as ``{"type": "log", ...}``.

Usage:
    python3 scripts/condense_stream.py < raw.jsonl > condensed.jsonl
"""

from __future__ import annotations

import json
import sys


def condense(event: dict) -> dict:
    part = event.get("part") or {}
    kind = part.get("type") or event.get("type")
    out: dict = {"ts": event.get("timestamp")}

    if kind in ("step-start", "step_start"):
        out["type"] = "step_start"
    elif kind in ("step-finish", "step_finish"):
        out["type"] = "step_finish"
        if part.get("reason"):
            out["reason"] = part["reason"]
        tokens = part.get("tokens")
        if isinstance(tokens, dict):
            kept = {key: tokens[key] for key in ("input", "output", "reasoning") if key in tokens}
            if kept:
                out["tokens"] = kept
        if isinstance(part.get("cost"), (int, float)):
            out["cost"] = part["cost"]
    elif kind == "text":
        out["type"] = "message"
        out["text"] = part.get("text", "")
    elif kind == "reasoning":
        out["type"] = "reasoning"
        out["text"] = part.get("text", "")
    elif kind in ("tool", "tool_use"):
        state = part.get("state") or {}
        out["type"] = "tool"
        out["tool"] = part.get("tool") or state.get("title") or "tool"
        if "input" in state:
            out["input"] = state["input"]
        if "output" in state:
            out["output"] = state["output"]
        if state.get("status"):
            out["status"] = state["status"]
        timing = state.get("time") or {}
        begin, end = timing.get("start"), timing.get("end")
        if isinstance(begin, (int, float)) and isinstance(end, (int, float)):
            out["time"] = {"start": begin, "end": end}
    elif kind == "background_wait":
        out["type"] = "background_wait"
        jobs = event.get("jobs", part.get("jobs"))
        if isinstance(jobs, list):
            kept_jobs = []
            for job in jobs:
                if not isinstance(job, dict):
                    continue
                kept = {key: job[key] for key in ("kind", "title") if key in job}
                if kept:
                    kept_jobs.append(kept)
            if kept_jobs:
                out["jobs"] = kept_jobs
    elif kind == "error" or event.get("type") == "error":
        out["type"] = "error"
        out["error"] = event.get("error") or part.get("error") or {}
    else:
        out["type"] = kind or "unknown"

    return out


def condense_line(line: str) -> dict:
    """Condense one raw line, keeping non-JSON lines as a log entry."""
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return {"type": "log", "text": line}
    return condense(event)


def main() -> int:
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        out.write(json.dumps(condense_line(line), ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
