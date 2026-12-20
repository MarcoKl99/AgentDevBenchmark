# Benchmark Results

Aggregated results for **Challenge 01 — Catalog API**: independent runs per
model, each an autonomous implement followed by an independent two-judge
(LLM-as-a-Judge) evaluation.

| | |
|---|---|
| Task | [`01-catalog-api/task`](01-catalog-api/task) |
| Judge panel | `deepinfra/zai-org/GLM-5.3#high`, `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1214#high` |
| Score range | 0–100 (weighted criteria, see the [README](README.md)) |
| Runs per model | 10 (bf16 reference arms: 5; bf16 Qwen 4: 2) |
| Aggregation | mean ± 95% CI (Student's *t*) and median ± bootstrap CI |
| Hardware | Apple Mac Studio M5 Max (128 GB) · local models via Ollama (MLX) · cloud via DeepInfra |
| Generated | `scripts/process_results.py`, 2026-12-20 |

## Design

The six implementers are three **generation-matched Qwen pairs** — for each
generation, a 4-bit model that fits on a single workstation against the same
family served at provider scale. The comparison answers one question:

> How close does the best model a developer can host locally — 4-bit quantized,
> on a single workstation, beside their own stack — come to the same model
> generation served at provider scale, on a realistic software-engineering task?

Family and generation are held fixed; **size** and **precision** vary. The
native-precision **bf16** runs are a reference arm: `local bf16 → local NVFP4`
isolates precision, `local NVFP4 → cloud` adds size and serving. Control is a
qualitative property of self-hosting, not a measured axis.

## Model footprints

`ollama list` / `ollama show`. The bf16 sizes are what motivated the pivot to
NVFP4: a 113 GB model leaves only ~11 GB of a 128 GB machine free — no room for
the developer's own stack.

| Model | Parameters | bf16 | NVFP4 | Max context |
|---|---:|---:|---:|---:|
| `qwen3.5:35b-a3b` | 35.1 B | 70 GB | 22 GB | 262 144 |
| `qwen3.8:27b` | 27.8 B | 55 GB | 18 GB | 262 144 |
| `qwen4:35b-a3b` | 56.8 B | 113 GB | 36 GB | 1 048 576 |

## Sibling pairs

The primary arm is the **4-bit (NVFP4)** local model — the one that fits beside
a developer's stack. The **bf16** rows are the native-precision reference arm;
**cloud** is the same generation at provider scale. Scores are mean ± 95% CI over
the runs, **Time** is the mean implement time, **Throughput** is tokens/second
(output + reasoning over generation-bound steps — those whose tool does not run a
shell command), and **Peak RAM** is the maximum system memory during the
implementer (the cloud models run remotely, so their footprint is not measured).

### Qwen 3.5

| Hosting | Model | Judge score | Median | Time | Throughput | Peak RAM | Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| local | `qwen3.5:35b-a3b-nvfp4` | **46.2** [42.9, 49.5] | 44.8 | 16.4 min | 91.7 | 69 GB | $0 |
| local (ref) | `qwen3.5:35b-a3b-mlx-bf16` | 48.6 [41.5, 55.7] | 47.5 | 17.9 min | 60.6 | — | $0 |
| cloud | `Qwen3.5-397B-A17B` | **58.6** [54.6, 62.6] | 58.2 | 9.3 min | 52.1 | n/a | $0.51 |

### Qwen 3.8

| Hosting | Model | Judge score | Median | Time | Throughput | Peak RAM | Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| local | `qwen3.8:27b-nvfp4` | **71.2** [69.6, 72.9] | 71.2 | 37.0 min | 60.9 | 91 GB | $0 |
| local (ref) | `qwen3.8:27b-mlx-bf16` | 72.8 [69.5, 76.1] | 71.5 | 97.7 min | 25.9 | — | $0 |
| cloud | `Qwen3.8-Max` | **78.5** [72.8, 84.3] | 75.0 | 26.1 min | 79.2 | n/a | $1.77 |

### Qwen 4

| Hosting | Model | Judge score | Median | Time | Throughput | Peak RAM | Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| local | `qwen4:35b-a3b-nvfp4` | **73.5** [71.3, 75.8] | 74.0 | 17.6 min | 115.7 | 62 GB | $0 |
| local (ref) | `qwen4:35b-a3b-mlx-bf16` | 70.2 [67.1, 73.4] | 70.2 | 173.8 min | 30.3 | — | $0 |
| cloud | `Qwen4-Max` | **82.7** [76.6, 88.8] | 78.5 | 8.4 min | 116.2 | n/a | $0.35 |

## Pair summary

How much does the cloud option buy over the local 4-bit model, per generation?

| Generation | Local NVFP4 | Cloud | Gap (cloud − local) | 95% CI |
|---|---:|---:|---:|---:|
| Qwen 3.5 | 46.2 | 58.6 | **+12.4** | [+7.6, +17.2] |
| Qwen 3.8 | 71.2 | 78.5 | **+7.3** | [+1.7, +12.9] |
| Qwen 4 | 73.5 | 82.7 | **+9.2** | [+3.1, +15.2] |

The gap is a consistent **~10 points** (mean +9.6), and **every pair is
statistically significant** (no interval crosses zero) — bought for $0.35–1.77
per run and 8–26 min, versus $0 and 16–38 min locally. The cloud models are also
far more variable (e.g. `Qwen3.8-Max` ranges 72–99, `Qwen4-Max` 73–96), while the
local runs cluster tightly. Note that the local **Qwen 3.8 (71.2) beats the cloud
Qwen 3.5 (58.6)**: a generation of local progress outweighs a cloud tier.

And the generation throughput, in tokens/second (local inference vs provider
serving):

| Generation | Local NVFP4 | Cloud |
|---|---:|---:|
| Qwen 3.5 | **91.7** | 52.1 |
| Qwen 3.8 | 60.9 | 79.2 |
| Qwen 4 | 115.7 | 116.2 |

The MoE local models (3.5, 4) generate *at least as fast* as their cloud siblings
— 4-bit weights are cheap to stream for a bandwidth-bound decode.

### Precision cost (bf16 → NVFP4)

The bf16 reference arm isolates what 4-bit quantization costs in quality:

| Generation | bf16 | NVFP4 | Δ |
|---|---:|---:|---:|
| Qwen 3.5 | 48.6 | 46.2 | −2.4 |
| Qwen 3.8 | 72.8 | 71.2 | −1.6 |
| Qwen 4 | 70.2 | 73.5 | +3.3 |

4-bit costs ~1.6–2.4 points (the Qwen 4 delta is within noise) — while generating
**1.5–3.8× faster** and roughly a third of the footprint. On Qwen 4 it also cuts
wall-clock from **174 min to 18 min**, though most of *that* gain is avoiding the
bf16 memory-pressure retries rather than raw speed.

## Judge agreement

The panel runs two independent judges; their per-run scores are averaged into
`judge_score`. The metrics below compare the two judges **per run** — each
observation is a pair `(GLM score, DeepSeek score)` for the *same* run, pooled
across all models. This is an inter-rater agreement measure, not a comparison
between models.

| Metric | Value |
|---|---:|
| GLM-5.3 mean score | 71.9 |
| DeepSeek-V4.1-Flash-1214 mean score | 63.3 |
| Mean signed difference (GLM − DeepSeek) | +8.6 |
| Mean absolute difference | 8.6 |
| Exact agreement (both judges equal) | 6% |
| Spearman ρ (GLM vs DeepSeek, per run) | 0.83 |
| Pearson r (GLM vs DeepSeek, per run) | 0.92 |

The panel agrees on **ranking** (r = 0.92, ρ = 0.83) but GLM is systematically
~9 points more generous; the mean of the two is used, which cancels the offset.

## Per-run scores

One column per run, plus the mean and median.

| Model | r1 | r2 | r3 | r4 | r5 | r6 | r7 | r8 | r9 | r10 | mean | median |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen3.5:35b-a3b-nvfp4` | 44.5 | 45.0 | 57.5 | 45.0 | 44.5 | 42.5 | 48.5 | 42.5 | 49.5 | 42.5 | 46.2 | 44.8 |
| `qwen3.5:35b-a3b-mlx-bf16` | 47.5 | 42.5 | 57.5 | 45.5 | 50.0 | — | — | — | — | — | 48.6 | 47.5 |
| `Qwen3.5-397B-A17B` | 55.0 | 64.0 | 55.5 | 64.5 | 48.5 | 64.0 | 57.0 | 53.5 | 59.5 | 64.5 | 58.6 | 58.2 |
| `qwen3.8:27b-nvfp4` | 70.5 | 74.0 | 72.0 | 68.0 | 68.0 | 70.0 | 74.0 | 72.0 | 70.5 | 73.5 | 71.2 | 71.2 |
| `qwen3.8:27b-mlx-bf16` | 72.0 | 71.5 | 71.5 | 77.5 | 71.5 | — | — | — | — | — | 72.8 | 71.5 |
| `Qwen3.8-Max` | 75.0 | 72.0 | 80.0 | 74.5 | 99.0 | 75.0 | 74.5 | 75.5 | 75.0 | 85.0 | 78.5 | 75.0 |
| `qwen4:35b-a3b-nvfp4` | 79.0 | 75.0 | 67.5 | 71.0 | 76.0 | 75.0 | 71.5 | 73.5 | 72.5 | 74.5 | 73.5 | 74.0 |
| `qwen4:35b-a3b-mlx-bf16` | 70.0 | 70.5 | — | — | — | — | — | — | — | — | 70.2 | 70.2 |
| `Qwen4-Max` | 77.0 | 93.5 | 86.0 | 74.5 | 93.0 | 73.0 | 95.5 | 78.5 | 77.5 | 78.5 | 82.7 | 78.5 |

## Notes

- **Cost** is the implementer's spend only. The local models cost nothing per
  token; the judge panel adds a small amount per run, independent of the
  implementer.
- Local models run through Ollama's **MLX** runtime; the primary arm is **NVFP4**
  (4-bit), the reference arm **bf16**.
- **Peak RAM** is the maximum system memory (active + wired + compressed) during
  the implementer. It tracks **run length**, not model size — the 262 144-token
  context makes the KV cache the dominant term.
- **Attempts:** every local NVFP4 run completed on its **first attempt** (no
  retries). The bf16 Qwen 4 runs, by contrast, spent ~90 % of their time in
  retries caused by memory pressure — the reason the local arm moved to NVFP4.
- The cloud provider rate-limited a couple of runs (HTTP 429); both were salvaged
  with valid results.
- Each run is an independent session; each judge evaluates the resulting project
  only, and never sees the implementation transcript.
- The implementers are disjoint from the judge panel, so no model evaluates its
  own output.
- The confidence interval is the small-sample Student's *t* interval.

## Reproduce

```bash
# Implement + judge, N runs per model (resumable):
scripts/benchmark.sh -n N 01-catalog-api/task \
  "deepinfra/Qwen/Qwen3.5-397B-A17B" \
  "deepinfra/Qwen/Qwen3.8-Max" \
  "deepinfra/Qwen/Qwen4-Max#high" \
  "ollama/qwen3.5:35b-a3b-nvfp4" \
  "ollama/qwen3.8:27b-nvfp4" \
  "ollama/qwen4:35b-a3b-nvfp4"

# Aggregate each model's runs into metrics_processed.json:
for d in 01-catalog-api/results/*/; do
  .venv/bin/python scripts/process_results.py "$d"
done

# Render the overview chart:
.venv/bin/python scripts/plot_results.py
```
