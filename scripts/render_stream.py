#!/usr/bin/env python3
"""Render OpenCode's ``--format json`` event stream as a pretty terminal log.

The benchmark runs the agent inside a container with
``opencode run --format json``, which emits newline-delimited JSON events. Raw
JSON is hard to read, so this filter turns the stream into a human-friendly
transcript:

* assistant text, with light Markdown (headings, bullets, ``code``, **bold**),
* tool calls with a one-line summary of their input and a truncated output,
* per-step token/cost summaries and a final tally,
* non-JSON lines (e.g. server logs) passed through untouched.

It is intentionally standard-library only, so ``scripts/benchmark.sh`` can pipe
the container output through the host's ``python3`` without extra dependencies.
Colours are disabled automatically when stdout is not a TTY and can be forced
off with ``--no-color`` or ``NO_COLOR``.

Usage:
    docker run ... | python3 scripts/render_stream.py [--no-color] [--full]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import textwrap

from condense_stream import condense_line

# Flush the trace file every N events instead of on every event, to cut I/O
# load. The file is also flushed on close, so an interrupted run keeps its log.
TRACE_FLUSH_EVERY = 50

# --------------------------------------------------------------------------- palette


class Palette:
    """ANSI styling that becomes a no-op when colour is disabled."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _style(self, code: str, text: str) -> str:
        if not self.enabled or text == "":
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._style("1", text)

    def dim(self, text: str) -> str:
        return self._style("2", text)

    def accent(self, text: str) -> str:
        return self._style("38;5;81", text)

    def muted(self, text: str) -> str:
        return self._style("38;5;245", text)

    def green(self, text: str) -> str:
        return self._style("38;5;78", text)

    def yellow(self, text: str) -> str:
        return self._style("38;5;221", text)

    def red(self, text: str) -> str:
        return self._style("38;5;203", text)

    def magenta(self, text: str) -> str:
        return self._style("38;5;177", text)

    def code(self, text: str) -> str:
        return self._style("38;5;222", text)


def use_colour(no_color: bool) -> bool:
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


# --------------------------------------------------------------------------- helpers

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_INLINE_RE = re.compile(r"(`[^`]*`|\*\*[^*]+\*\*)")


def sanitize(text: str) -> str:
    """Strip ANSI escapes and stray control characters from tool output."""
    text = _ANSI_RE.sub("", text).replace("\r", "")
    return "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)


def truncate(text: str, width: int) -> str:
    if width > 1 and len(text) > width:
        return text[: width - 1] + "…"
    return text


def one_line(text: str, width: int) -> str:
    return truncate(" ".join(text.split()), width)


def human_tokens(value: int | None) -> str:
    value = value or 0
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def human_ms(ms: float | None) -> str:
    if not ms or ms < 0:
        return ""
    seconds = ms / 1000.0
    if seconds < 1:
        return f"{int(ms)}ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}m{rest:02d}s"


def dig(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def inline_markdown(text: str, palette: Palette) -> str:
    out = []
    for part in _INLINE_RE.split(text):
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            out.append(palette.code(part[1:-1]))
        elif part.startswith("**") and part.endswith("**") and len(part) >= 4:
            out.append(palette.bold(part[2:-2]))
        else:
            out.append(part)
    return "".join(out)


def tool_summary(tool: str, data) -> str:
    if not isinstance(data, dict):
        return ""
    preferred = {
        "shell": ("command",),
        "read": ("filePath",),
        "write": ("filePath",),
        "edit": ("filePath",),
        "glob": ("pattern",),
        "grep": ("pattern",),
        "list": ("path",),
        "webfetch": ("url",),
        "websearch": ("query",),
        "task": ("description", "prompt"),
    }.get(tool, ())
    for key in preferred:
        if isinstance(data.get(key), str):
            return data[key]
    for value in data.values():
        if isinstance(value, str):
            return value
    return ""


class BlockWriter:
    """Stream wrapper that labels only the first line of each block.

    ``start_block`` marks a new block; the first non-empty line written after it
    is prefixed with ``prefix``, and every following line of the same block is
    indented with ``continuation`` (spaces matching the prefix width) so the
    label appears once per block rather than on every line.
    """

    def __init__(self, stream, prefix: str = "", continuation: str = "") -> None:
        self.stream = stream
        self.prefix = prefix
        self.continuation = continuation
        self.buffer = ""
        self.at_start = True
        self.label_block = True

    def start_block(self, label: bool = True) -> None:
        self.at_start = True
        self.label_block = label

    def write(self, text: str) -> int:
        if not self.prefix:
            return self.stream.write(text)
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line == "":
                self.stream.write("\n")
            else:
                lead = self.prefix if (self.at_start and self.label_block) else self.continuation
                self.stream.write(lead + line + "\n")
                self.at_start = False
        return len(text)

    def flush(self) -> None:
        if self.buffer:
            lead = self.prefix if (self.at_start and self.label_block) else self.continuation
            self.stream.write(lead + self.buffer)
            self.buffer = ""
        self.stream.flush()


# --------------------------------------------------------------------------- renderer

GUTTER = "  │ "


class Renderer:
    def __init__(self, out, palette: Palette, width: int, max_lines: int,
                 show_reasoning: bool = True) -> None:
        self.out = out
        self.palette = palette
        self.width = width
        self.max_lines = max_lines
        self.show_reasoning = show_reasoning
        self.step = 0
        self.tool_calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.cost = 0.0

    # -- events -------------------------------------------------------------

    def _start_block(self, label: bool = True) -> None:
        start = getattr(self.out, "start_block", None)
        if start is not None:
            start(label)

    def handle(self, event: dict) -> None:
        etype = event.get("type")
        part = event.get("part") or {}
        ptype = part.get("type") or etype

        # Only the non-grey blocks (messages, tool calls, reasoning, errors) get
        # the stage label; structural lines (step rules, summaries) do not.
        labelled = ptype in ("text", "reasoning", "tool", "tool_use") or etype == "error"
        self._start_block(label=labelled)
        if ptype in ("step-start", "step_start"):
            self._step_start()
        elif ptype == "text":
            self._text(part.get("text") or "")
        elif ptype == "reasoning":
            self._reasoning(part.get("text") or "")
        elif ptype in ("tool", "tool_use"):
            self._tool(part)
        elif ptype in ("step-finish", "step_finish"):
            self._step_finish(part)
        elif etype == "error":
            self._error(event)
        else:
            label = part.get("type") or etype or "?"
            self.out.write("  " + self.palette.muted(f"· {label}") + "\n")

    def _step_start(self) -> None:
        self.step += 1
        label = f" step {self.step} "
        rule = "─" * max(0, self.width - len(label) - 4)
        self.out.write("  " + self.palette.muted(f"──{label}{rule}") + "\n")

    def _text(self, text: str) -> None:
        if not text.strip():
            return
        palette = self.palette
        in_code = False
        for raw in text.split("\n"):
            stripped = raw.strip()
            if stripped.startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                self.out.write(palette.accent(GUTTER) + palette.code(raw) + "\n")
                continue
            if not stripped:
                self.out.write("\n")
                continue
            heading = re.match(r"^#{1,6}\s+(.*)$", raw)
            if heading:
                body = palette.bold(palette.accent(inline_markdown(heading.group(1), palette)))
                self.out.write(palette.accent(GUTTER) + body + "\n")
                continue
            bullet = re.match(r"^(\s*)[-*]\s+(.*)$", raw)
            indent, body = (bullet.group(1), bullet.group(2)) if bullet else ("", raw)
            available = max(20, self.width - len(GUTTER) - len(indent) - 2)
            for index, chunk in enumerate(textwrap.wrap(body, width=available) or [""]):
                marker = ("• " if index == 0 else "  ") if bullet else ""
                styled = palette.accent(marker) + inline_markdown(chunk, palette)
                self.out.write(palette.accent(GUTTER) + indent + styled + "\n")

    def _reasoning(self, text: str) -> None:
        if not text.strip() or not self.show_reasoning:
            return
        palette = self.palette
        self.out.write("  " + palette.magenta("✻ thinking") + "\n")
        available = max(20, self.width - 6)
        for raw in text.split("\n"):
            for chunk in textwrap.wrap(raw, width=available) or [""]:
                self.out.write("      " + palette.dim(chunk) + "\n")

    def _tool(self, part: dict) -> None:
        self.tool_calls += 1
        palette = self.palette
        state = part.get("state") or {}
        tool = part.get("tool") or state.get("title") or "tool"
        status = state.get("status") or ""
        icon = {
            "completed": palette.green("✔"),
            "error": palette.red("✘"),
            "running": palette.yellow("…"),
        }.get(status, palette.muted("·"))
        summary = one_line(tool_summary(tool, state.get("input")), self.width - len(tool) - 12)
        header = f"  {icon} {palette.yellow(tool)}"
        if summary:
            header += "  " + palette.bold(summary)
        self.out.write(header + "\n")

        output = state.get("output")
        if isinstance(output, str) and output.strip():
            lines = sanitize(output).rstrip("\n").split("\n")
            for line in lines[: self.max_lines]:
                self.out.write("      " + palette.muted(truncate(line, self.width - 6)) + "\n")
            if len(lines) > self.max_lines:
                extra = len(lines) - self.max_lines
                self.out.write("      " + palette.muted(f"… (+{extra} more lines)") + "\n")

        time = state.get("time") or {}
        duration = human_ms((time.get("end") or 0) - (time.get("start") or 0)) if time.get("start") else ""
        exit_code = dig(state, "metadata", "metadata", "exit")
        foot = []
        if duration:
            foot.append(palette.muted(duration))
        if isinstance(exit_code, int) and exit_code != 0:
            foot.append(palette.red(f"exit {exit_code}"))
        if foot:
            self.out.write("      " + " · ".join(foot) + "\n")

    def _step_finish(self, part: dict) -> None:
        palette = self.palette
        tokens = part.get("tokens") or {}
        tokens_in = tokens.get("input") or 0
        tokens_out = tokens.get("output") or 0
        reasoning = tokens.get("reasoning") or 0
        cost = part.get("cost")
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        if isinstance(cost, (int, float)):
            self.cost += cost

        bits = []
        if part.get("reason"):
            bits.append(part["reason"])
        bits.append(f"↑{human_tokens(tokens_in)} ↓{human_tokens(tokens_out)}")
        if reasoning:
            bits.append(f"✻{human_tokens(reasoning)}")
        if isinstance(cost, (int, float)):
            bits.append(f"${cost:.4f}")
        self.out.write("  " + palette.green("✔") + " " + palette.muted(f"step {self.step} · " + " · ".join(bits)) + "\n")

    def _error(self, event: dict) -> None:
        palette = self.palette
        error = event.get("error") or dig(event, "part", "error")
        if isinstance(error, dict):
            kind = str(error.get("type") or "error")
            message = str(error.get("message") or "")
        else:
            kind = "error"
            message = str(error or event.get("message") or dig(event, "part", "text") or "")
        available = max(20, self.width - len(kind) - 8)
        line = "  " + palette.red("✘") + " " + palette.bold(kind)
        if message:
            line += "  " + palette.red(one_line(message, available))
        self.out.write(line + "\n")

    # -- footer -------------------------------------------------------------

    def finish(self) -> None:
        self._start_block(label=False)
        palette = self.palette
        bits = [f"{self.step} step{'s' if self.step != 1 else ''}"]
        bits.append(f"{self.tool_calls} tool call{'s' if self.tool_calls != 1 else ''}")
        bits.append(f"↑{human_tokens(self.tokens_in)} ↓{human_tokens(self.tokens_out)}")
        if self.cost:
            bits.append(f"${self.cost:.4f}")
        rule = "─" * max(0, self.width - len(" · ".join(bits)) - 22)
        self.out.write("  " + palette.muted("── " + " · ".join(bits) + " " + rule) + "\n")


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pretty-print an OpenCode --format json event stream.")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colours")
    parser.add_argument("--width", type=int, default=None, help="output width (default: terminal width)")
    parser.add_argument("--max-lines", type=int, default=20, help="max tool output lines to show (default: 20)")
    parser.add_argument("--full", action="store_true", help="show the full tool output")
    parser.add_argument("--no-reasoning", action="store_true", help="hide reasoning/thinking blocks")
    parser.add_argument("--title", default=None, help="optional banner printed before the stream")
    parser.add_argument("--label", default=None, help="label the first line of each block with [LABEL]")
    parser.add_argument("--trace", required=True, help="file to write the condensed trace to as it streams")
    args = parser.parse_args(argv)

    palette = Palette(use_colour(args.no_color))
    label_plain = f"[{args.label}] " if args.label else ""
    if args.label:
        colour = palette.magenta if args.label == "judge" else palette.accent
        prefix = palette.bold(colour(label_plain))
        continuation = " " * len(label_plain)
    else:
        prefix = continuation = ""
    width = max(40, args.width or shutil.get_terminal_size((100, 24)).columns)
    content_width = max(20, width - len(label_plain))
    max_lines = 10**9 if args.full else args.max_lines

    out = BlockWriter(sys.stdout, prefix, continuation)
    renderer = Renderer(out, palette, content_width, max_lines, show_reasoning=not args.no_reasoning)
    if args.title:
        out.start_block(label=True)
        out.write("  " + palette.bold(palette.accent(args.title)) + "\n")

    # Mirror the stream into the condensed trace file, flushed per event so an
    # interrupted run still keeps everything written so far.
    trace = open(args.trace, "w", encoding="utf-8")
    pending = 0
    try:
        for raw in sys.stdin:
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            trace.write(json.dumps(condense_line(line), ensure_ascii=False) + "\n")
            pending += 1
            if pending >= TRACE_FLUSH_EVERY:
                trace.flush()
                pending = 0
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                out.start_block(label=False)
                out.write(palette.dim(line) + "\n")
                out.flush()
                continue
            try:
                renderer.handle(event)
            except Exception:
                # Never let a single malformed event kill the live stream.
                out.start_block(label=False)
                out.write(palette.dim(line) + "\n")
            out.flush()

        renderer.finish()
        out.flush()
    finally:
        trace.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        # Downstream (e.g. `head`) closed the pipe; exit quietly.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        raise SystemExit(0)
    except KeyboardInterrupt:
        # Interrupted mid-run; the trace written so far is already on disk.
        raise SystemExit(130)
