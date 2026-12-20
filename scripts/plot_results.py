#!/usr/bin/env python3
"""Render the benchmark overview card.

Reads the aggregated results from
``<task>/results/<model-id>/metrics_processed.json`` (produced by
``scripts/process_results.py``) and renders the overview card to
``charts/overview.png``.

The judge score is the mean over all runs with a 95% confidence interval
(whiskers on the score bar and on the scatter plot); time and cost are means of
the implementer stage.

Run with:
    uv run python scripts/plot_results.py
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, to_rgb  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch  # noqa: E402
from matplotlib.ticker import FixedLocator, NullLocator  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent
RESULTS_ROOTS = {
    1: ROOT / "01-catalog-api" / "results",
}

# Nicer display names; unknown model ids fall back to their directory name.
DISPLAY_NAMES = {
    "Qwen3.5-397B-A17B": "Qwen3.5 397B (cloud)",
    "Qwen3.8-Max": "Qwen3.8 Max (cloud)",
    "Qwen4-Max": "Qwen4 Max (cloud)",
    "qwen3.5:35b-a3b-mlx-bf16": "Qwen3.5 35B (local)",
    "qwen3.8:27b-mlx-bf16": "Qwen3.8 27B (local)",
    "qwen4:35b-a3b-mlx-bf16": "Qwen4 35B (local)",
}


@dataclass
class ModelResult:
    model: str
    local: bool
    score: float
    score_ci: float
    minutes: float
    cost: float
    samples: int

    @property
    def hosting(self) -> str:
        return "local" if self.local else "cloud"


@dataclass
class Task:
    number: int
    name: str
    models: list[ModelResult]


# --------------------------------------------------------------------------- loading


def detect_local(model_dir: Path) -> bool:
    """A model is local when its provider is Ollama (run by the benchmark host)."""
    for run in sorted(model_dir.glob("run-*/metrics.json")):
        provider = json.loads(run.read_text(encoding="utf-8")).get("implement_model", "")
        return provider.startswith("ollama/")
    return False


def load_models(results_dir: Path) -> list[ModelResult]:
    models: list[ModelResult] = []
    for model_dir in sorted(p for p in results_dir.iterdir() if p.is_dir()):
        processed = model_dir / "metrics_processed.json"
        if not processed.is_file():
            continue
        data = json.loads(processed.read_text(encoding="utf-8"))
        metrics = data["metrics"]
        model_id = data["model_id"]
        models.append(ModelResult(
            model=DISPLAY_NAMES.get(model_id, model_id),
            local=detect_local(model_dir),
            score=metrics["judge_score"]["mean"],
            score_ci=metrics["judge_score"]["half_range"] or 0.0,
            minutes=(metrics["implement_seconds"]["mean"] or 0.0) / 60.0,
            cost=metrics["implement_cost_usd"]["mean"] or 0.0,
            samples=data["samples"],
        ))
    return models


def load_tasks() -> list[Task]:
    return [Task(1, "Catalog API", load_models(RESULTS_ROOTS[1]))]


# The judge panel actually used, read back from the runs (falls back to the
# harness default). Judges are shown as short names, joined with " + ".
DEFAULT_JUDGE_PANEL = ["zai-org/GLM-5.3", "deepseek-ai/DeepSeek-V4.1-Flash-1214"]


def load_judge_panel() -> list[str]:
    panel: list[str] = []
    for results_dir in RESULTS_ROOTS.values():
        if not results_dir.is_dir():
            continue
        for run in sorted(results_dir.glob("*/run-*/metrics.json")):
            for judge in json.loads(run.read_text(encoding="utf-8")).get("judge_models", []):
                name = judge.split("/")[-1].split("#")[0]
                if name not in panel:
                    panel.append(name)
    return panel or DEFAULT_JUDGE_PANEL


# --------------------------------------------------------------------------- design

JUDGE = " + ".join(load_judge_panel())
HARDWARE = "Apple M5 Max"

OUT = ROOT / "charts"
DPI = 200  # 1600 x 900 canvas -> 3200 x 1800 px
BENCHMARK_NAME = "AGENTIC CODING BENCHMARK"

# First available font wins; DejaVu Sans ships with matplotlib and covers ✓ / ✗.
FONTS = ("Inter", "Avenir Next", "SF Pro Display", "Helvetica Neue", "Helvetica", "Arial")

C = {
    "bg": "#090D18",
    "card": "#111827",
    "card_edge": "#1F2A44",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
    "track": "#1E293B",
    "accent": "#38BDF8",
    "local": "#2DD4BF",
    "cloud": "#A78BFA",
    "pass": "#34D399",
    "warn": "#FBBF24",
    "fail": "#FB7185",
    "on_color": "#0B1020",
}
GLOWS = [(0.0, 1.0, "#1D4ED8", 0.38, 0.38), (1.0, 0.0, "#7C3AED", 0.30, 0.42)]  # x, y, colour, strength, size


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def top(self) -> float:
        return self.y + self.h


# Geometry in pixels at 100 dpi, origin bottom left.
W, H, M = 1600, 900, 56
KPIS = Box(56, 616, 1488, 112)
BOARD = Box(56, 84, 920, 512)
PLOT = Box(996, 84, 548, 512)
ROWS_BOTTOM, ROWS_TOP = BOARD.y + 20, BOARD.top - 69


# --------------------------------------------------------------------------- helpers


def fmt_minutes(minutes: float) -> str:
    total = round(minutes * 60)
    hours, rest = divmod(total, 3600)
    mins, secs = divmod(rest, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m {secs:02d}s"


def fmt_cost(cost: float) -> str:
    return f"${cost:.2f}"


def split_model(name: str) -> tuple[str, str]:
    """``qwen3.8:27b-mlx-bf16`` -> (``qwen3.8``, ``27b-mlx-bf16``)."""
    base, _, tag = name.partition(":")
    return base, tag


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def mix(color: str, other: str, amount: float) -> tuple[float, float, float]:
    a, b = np.array(to_rgb(color)), np.array(to_rgb(other))
    return tuple(a + (b - a) * amount)


def setup_fonts() -> None:
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    available = {font.name for font in font_manager.fontManager.ttflist}
    primary = next((name for name in FONTS if name in available), "DejaVu Sans")
    plt.rcParams["font.family"] = [primary, "DejaVu Sans"]


# --------------------------------------------------------------------------- drawing


@dataclass
class Point:
    rank: int
    minutes: float
    score: float
    score_ci: float
    hosting: str


class Card:
    """A 1600 x 900 canvas whose data coordinates are pixels at 100 dpi."""

    def __init__(self):
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
        self.ax = self.fig.add_axes((0, 0, 1, 1))
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(0, H)
        self.ax.set_autoscale_on(False)
        self.ax.axis("off")
        self._background()

    def _background(self) -> None:
        ny, nx = 240, round(240 * W / H)
        yy, xx = np.mgrid[0 : 1 : ny * 1j, 0 : 1 : nx * 1j]
        image = np.ones((ny, nx, 3)) * np.array(to_rgb(C["bg"]))
        for cx, cy, color, strength, sigma in GLOWS:
            weight = strength * np.exp(-(((xx - cx) * W / H) ** 2 + (yy - cy) ** 2) / (2 * sigma**2))
            image += weight[..., None] * (np.array(to_rgb(color)) - image)
        self.ax.imshow(np.clip(image, 0, 1), extent=(0, W, 0, H), origin="lower", aspect="auto",
                       interpolation="bicubic", zorder=0)

    def text(self, x, y, s, size, color=None, weight="normal", ha="left", va="center", z=10):
        return self.ax.text(x, y, s, fontsize=size, color=color or C["text"], fontweight=weight,
                            ha=ha, va=va, zorder=z)

    def box(self, x, y, w, h, color, radius, alpha=1.0, edge=None, z=2):
        radius = min(radius, w / 2, h / 2)
        patch = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={radius}",
                               facecolor=color, alpha=alpha, edgecolor=edge or "none", linewidth=1, zorder=z)
        self.ax.add_patch(patch)
        return patch

    def panel(self, area: Box) -> None:
        self.box(area.x, area.y, area.w, area.h, C["card"], 24, alpha=0.78, z=1)
        self.box(area.x, area.y, area.w, area.h, "none", 24, edge=C["card_edge"], z=1.1)

    def gradient_bar(self, x, y, w, h, color) -> None:
        if w <= 0:
            return
        clip = self.box(x, y, w, h, "none", h / 2, z=4)
        cmap = LinearSegmentedColormap.from_list("bar", [mix(color, C["bg"], 0.45), color])
        image = self.ax.imshow(np.linspace(0, 1, 256).reshape(1, -1), extent=(x, x + w, y, y + h), cmap=cmap,
                               aspect="auto", interpolation="bicubic", zorder=4)
        image.set_clip_path(clip)

    def pill(self, x, y, label, color, size=9.5, ha="left", h=26) -> None:
        w = 24 + len(label) * size * 0.95
        left = x - w if ha == "right" else x
        self.box(left, y - h / 2, w, h, color, h / 2, alpha=0.16, z=5)
        self.text(left + w / 2, y, label, size, color, weight="bold", ha="center", z=6)

    def dot(self, x, y, color, r=5) -> None:
        self.ax.add_patch(Circle((x, y), r, color=color, zorder=6))

    def header(self, kicker: str, title: str, subtitle: str, badge: str, badge_color: str) -> None:
        self.text(M, 852, kicker, 11, C["accent"], weight="bold")
        self.pill(W - M, 852, badge.upper(), badge_color, size=10, ha="right", h=30)
        self.text(M, 804, title, 38, weight="bold")
        self.text(M, 760, subtitle, 13.5, C["muted"])

    def kpis(self, tiles: list[tuple[str, str, str, str]]) -> None:
        gap = 16
        w = (KPIS.w - gap * (len(tiles) - 1)) / len(tiles)
        y, h = KPIS.y, KPIS.h
        for index, (label, value, sub, color) in enumerate(tiles):
            x = KPIS.x + index * (w + gap)
            self.panel(Box(x, y, w, h))
            self.box(x + 20, y + h - 6, 36, 3, color, 1.5, z=3)
            self.text(x + 20, y + h - 29, label, 9.5, C["muted"], weight="bold")
            self.text(x + 20, y + h * 0.47, value, 28, color, weight="bold")
            self.text(x + 20, y + 21, truncate(sub, int(w / 8.2)), 10, C["muted"])

    def legend(self, x: float, y: float, align: str) -> None:
        items = [("Local", C["local"]), ("Cloud", C["cloud"])]
        widths = [22 + len(label) * 7.4 for label, _ in items]
        if align == "right":
            x -= sum(widths) + 20 * (len(items) - 1)
        for (label, color), width in zip(items, widths):
            self.text(x, y, "●", 11, color, weight="bold")
            self.text(x + 22, y, label, 10, C["muted"])
            x += width + 20

    def footer(self, samples: int) -> None:
        self.text(M, 53, f"Judge: {JUDGE}  ·  Score 0–100  ·  mean of {samples} runs, whiskers = 95% CI",
                  9.5, C["muted"])
        self.text(M, 31, f"* Local models run on {HARDWARE}; cloud models via provider APIs", 9.5, C["muted"])

    def scatter(self, title: str, points: list[Point], x_label: str) -> None:
        self.panel(PLOT)
        self.text(PLOT.x + 28, PLOT.top - 34, title, 13, weight="bold")
        legend_below = len(title) * 11 + 300 > PLOT.w
        if legend_below:
            self.legend(PLOT.x + 28, PLOT.top - 62, align="left")
        else:
            self.legend(PLOT.right - 28, PLOT.top - 34, align="right")
        note_y = PLOT.top - (90 if legend_below else 62)
        self.text(PLOT.x + 28, note_y, "Numbers match the rank in the table", 9.5, C["muted"])

        left, bottom = PLOT.x + 84, PLOT.y + 70
        width, height = PLOT.w - 84 - 40, note_y - 30 - bottom
        ax = self.fig.add_axes((left / W, bottom / H, width / W, height / H))
        ax.set_facecolor("none")
        for spine in ax.spines.values():
            spine.set_visible(False)

        minutes = [p.minutes for p in points]
        lo, hi = min(minutes) / 1.4, max(minutes) * 1.4
        ax.set_xscale("log")
        ax.set_xlim(lo, hi)
        ax.set_ylim(0, 112)
        ticks = [v for v in (1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720) if lo <= v <= hi]
        while len(ticks) > 5:
            ticks = ticks[::2]
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.set_xticklabels([f"{v:g} min" if v < 60 else f"{v / 60:g} h" for v in ticks])
        ax.yaxis.set_major_locator(FixedLocator([0, 25, 50, 75, 100]))
        ax.tick_params(colors=C["muted"], labelsize=10, length=0, pad=8)
        ax.grid(color=C["card_edge"], linewidth=1)
        ax.set_axisbelow(True)
        ax.set_ylabel("Judge score", color=C["muted"], fontsize=10, labelpad=10)
        ax.set_xlabel(x_label, color=C["muted"], fontsize=10, labelpad=10)

        ax.errorbar([p.minutes for p in points], [p.score for p in points],
                    yerr=[p.score_ci for p in points], fmt="none",
                    ecolor=C["muted"], elinewidth=1.2, capsize=4, zorder=2)
        for p in points:
            color = C[p.hosting]
            for size, alpha in ((1300, 0.06), (680, 0.10), (380, 0.16)):
                ax.scatter(p.minutes, p.score, s=size, color=color, alpha=alpha, linewidths=0, zorder=2)
            ax.scatter(p.minutes, p.score, s=380, color=color, edgecolors=C["card"], linewidths=2, zorder=3)
            ax.annotate(f"{p.rank}", (p.minutes, p.score), ha="center", va="center", fontsize=9, fontweight="bold",
                        color=C["on_color"], zorder=4)


def table_rows(card: Card, n: int) -> tuple[list[float], float]:
    """Draw the row separators; return the row centres and a font scale for many rows."""
    row_h = min(74.0, (ROWS_TOP - ROWS_BOTTOM) / n)
    for i in range(1, n):
        y = ROWS_TOP - i * row_h
        card.ax.plot([BOARD.x + 24, BOARD.right - 24], [y, y], color=C["card_edge"], linewidth=1, zorder=2)
    return [ROWS_TOP - (i + 0.5) * row_h for i in range(n)], min(1.0, row_h / 66)


def model_cell(card: Card, rank: int, model: str, hosting: str, y: float, scale: float, max_chars: int) -> None:
    x = BOARD.x
    card.text(x + 28, y, f"{rank:02d}", 13 * scale, C["accent"] if rank == 1 else C["muted"], weight="bold")
    card.text(x + 68, y + 11 * scale, truncate(model, max_chars), 15.5 * scale, weight="bold")
    card.dot(x + 73, y - 13 * scale, C[hosting], r=4.5 * scale)
    card.text(x + 84, y - 13 * scale, hosting.upper(), 10 * scale, C["muted"])


def score_bar(card: Card, x0: float, w: float, y: float, score: float, score_ci: float, color: str,
              scale: float) -> None:
    h = 12 * scale
    card.box(x0, y - h / 2, w, h, C["track"], h / 2, z=3)
    card.gradient_bar(x0, y - h / 2, w * min(score, 100) / 100, h, color)
    # 95% confidence interval as a whisker on the score axis.
    lo = x0 + w * max(score - score_ci, 0) / 100
    hi = x0 + w * min(score + score_ci, 100) / 100
    card.ax.plot([lo, hi], [y, y], color=C["text"], linewidth=1.3, zorder=5)
    for x in (lo, hi):
        card.ax.plot([x, x], [y - h * 0.5, y + h * 0.5], color=C["text"], linewidth=1.3, zorder=5)
    card.text(x0 + w + 14, y, f"{score:.1f}", 17 * scale, weight="bold")


def time_and_cost(card: Card, y: float, minutes: float, cost: float, scale: float) -> None:
    card.text(BOARD.right - 110, y, fmt_minutes(minutes), 13 * scale, weight="bold", ha="right")
    card.text(BOARD.right - 28, y, fmt_cost(cost), 13 * scale, C["muted"] if cost == 0 else C["text"],
              weight="bold", ha="right")


def column_headers(card: Card, title: str, columns: list[tuple[float, str, str]]) -> None:
    y = BOARD.top - 34
    card.text(BOARD.x + 28, y, title, 13, weight="bold")
    for x, label, ha in columns + [(BOARD.right - 110, "TIME*", "right"), (BOARD.right - 28, "COST", "right")]:
        card.text(x, y, label, 9, C["muted"], weight="bold", ha=ha)


# --------------------------------------------------------------------------- card


def overview_card(tasks: list[Task]) -> Card:
    card = Card()
    models: dict[str, dict[int, ModelResult]] = {}
    for task in tasks:
        for result in task.models:
            models.setdefault(result.model, {})[task.number] = result

    def mean_score(model: str) -> float:
        return mean(r.score for r in models[model].values())

    def total_minutes(model: str) -> float:
        return sum(r.minutes for r in models[model].values())

    def is_local(model: str) -> bool:
        return next(iter(models[model].values())).local

    def score_ci(model: str) -> float:
        return next(iter(models[model].values())).score_ci

    def samples(model: str) -> int:
        return max(r.samples for r in models[model].values())

    ranking = sorted(models, key=lambda m: (-mean_score(m), total_minutes(m)))
    n_local = sum(is_local(m) for m in ranking)
    total_runs = sum(samples(m) for m in ranking)
    per_model = max(samples(m) for m in ranking)
    multi = len(tasks) > 1

    card.header(
        kicker=BENCHMARK_NAME,
        title="Local vs. Cloud AI Agents",
        subtitle=f"{len(ranking)} AI coding agents – "
                 + (f"{len(tasks)} Coding Challenges" if multi else f"{tasks[0].name} Challenge"),
        badge=f"{len(tasks)} task{'s' if multi else ''}",
        badge_color=C["accent"],
    )

    top = ranking[0]
    tiles = [
        ("MODELS", str(len(ranking)), f"{n_local} local  ·  {len(ranking) - n_local} cloud", C["text"]),
        ("RUNS", str(total_runs), f"{per_model} per model", C["accent"]),
        ("TOP SCORE", f"{mean_score(top):.1f}", split_model(top)[0], C["text"]),
    ]
    local_models = [m for m in ranking if is_local(m)]
    if local_models:
        best_local = max(local_models, key=mean_score)
        tiles.append(("BEST LOCAL", f"{mean_score(best_local):.1f}", split_model(best_local)[0], C["local"]))
    else:
        tiles.append(("BEST LOCAL", "–", "no local model", C["local"]))
    card.kpis(tiles)

    card.panel(BOARD)
    rows, scale = table_rows(card, len(ranking))

    # Size the model-name column to the longest full name so nothing is cut off.
    name_x = BOARD.x + 68
    char_px = 15.5 * scale * 0.9
    longest = max(len(m) for m in ranking)
    cell_w, cell_gap = 70, 10
    bar_end = BOARD.right - 226
    name_end = min(name_x + longest * char_px + 10, bar_end - 28 - 150)
    if multi:
        cells_x0 = name_end
        bar_x0 = cells_x0 + len(tasks) * (cell_w + cell_gap) + 20
        task_columns = [(cells_x0 + i * (cell_w + cell_gap) + cell_w / 2, f"TASK {t.number}", "center")
                        for i, t in enumerate(tasks)]
        columns = task_columns + [(bar_x0, "JUDGE SCORE", "left")]
    else:
        cells_x0 = None
        bar_x0 = name_end
        columns = [(bar_x0, "JUDGE SCORE", "left")]
    bar_w = bar_end - bar_x0 - 28
    column_headers(card, "RESULTS", columns)

    score_cmap = LinearSegmentedColormap.from_list(
        "score", [(0, C["fail"]), (0.5, C["fail"]), (0.75, C["warn"]), (1, C["pass"])])
    max_chars = int((name_end - name_x) / char_px) + 1
    for rank, (model, y) in enumerate(zip(ranking, rows), start=1):
        hosting = "local" if is_local(model) else "cloud"
        model_cell(card, rank, model, hosting, y, scale, max_chars=max_chars)
        if cells_x0 is not None:
            for index, task in enumerate(tasks):
                x, h = cells_x0 + index * (cell_w + cell_gap), 44 * scale
                result = models[model].get(task.number)
                if result is None:
                    card.box(x, y - h / 2, cell_w, h, C["track"], 10, z=3)
                    card.text(x + cell_w / 2, y, "–", 13 * scale, C["muted"], ha="center")
                    continue
                color = score_cmap(result.score / 100)
                card.box(x, y - h / 2, cell_w, h, color, 10, alpha=0.18, z=3)
                card.text(x + cell_w / 2, y, f"{result.score:.1f}", 15 * scale, color, weight="bold", ha="center")
        score_bar(card, bar_x0, bar_w, y, mean_score(model), score_ci(model), C[hosting], scale)
        time_and_cost(card, y, total_minutes(model), sum(r.cost for r in models[model].values()), scale)

    card.scatter("QUALITY VS. SPEED" + ("  ·  ALL TASKS" if multi else ""),
                 [Point(rank, total_minutes(m), mean_score(m), score_ci(m),
                        "local" if is_local(m) else "cloud")
                  for rank, m in enumerate(ranking, start=1)],
                 ("Total" if multi else "Autonomous") + " completion time* (log scale)")
    card.footer(per_model)
    return card


def main() -> None:
    setup_fonts()
    OUT.mkdir(exist_ok=True)
    card = overview_card(load_tasks())
    card.fig.savefig(OUT / "overview.png", dpi=DPI, facecolor=C["bg"])
    plt.close(card.fig)
    print("wrote charts/overview.png")


if __name__ == "__main__":
    main()
