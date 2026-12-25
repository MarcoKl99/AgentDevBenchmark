# AgentDevBenchmark – Multi-Agent Extension

## Motivation

The existing AgentDevBenchmark evaluates the software engineering capabilities of locally hosted LLMs against larger cloud-based models.

This extension investigates whether intelligent system architecture, agent specialization, and collaboration can compensate for limited individual model capabilities without increasing model size.

The broader objective is to explore how AI capabilities can be maximized under computational and memory constraints, contributing to the development of efficient and sovereign AI systems.

## Research Question

**Can smaller, locally hosted LLMs achieve software engineering performance comparable to larger models through multi-agent collaboration under constrained computational resources?**

## Experimental Design

The existing benchmark infrastructure will be extended to evaluate the following configurations:

| Configuration | Description |
|---|---|
| Self-Reflection | Single agent with iterative review and correction |
| Static Multi-Agent | Multiple agents with predefined roles and responsibilities |
| Dynamic Multi-Agent | Adaptive task decomposition, delegation, and collaboration |

**Note:** The single agent results from the recent runs will be reused as references.

Potential agent roles include:

- **Planner:** Requirement analysis and task decomposition.
- **Developer:** Software implementation.
- **Reviewer:** Code review and correctness verification.
- **Tester:** Test generation, execution, and defect identification.

## Implementation Notes

The **Static Multi-Agent** configuration is implemented as OpenCode agent
definitions under `.opencode/multi-agent/agents/`: an orchestrator primary agent
plus the planner, developer, tester and reviewer subagents. It is launched with
`scripts/benchmark_multi_agent.sh`, which has the same CLI interface as
`scripts/benchmark.sh`. Every agent runs on the model passed on the command line
(subagents inherit the orchestrator's model), the judge panel, prompt and
aggregation are unchanged, and multi-agent results are written separately under
`results-multi-agent/`.

### Orchestration finding: smaller models need an explicit subagent protocol

OpenCode V2 runs subagents in the background: the `subagent` tool returns
immediately with a session ID, and the parent receives a
`<background-result kind="subagent">` message when the child goes idle. The
parent must **end its turn** for that result to be delivered; the harness then
sees a `background_wait` with `kind: "subagent"`, which is normal work rather
than a hang.

In the first real static multi-agent runs the larger model (Qwen4-Max) followed
this naturally: it launched the planner, ended its turn, received the result and
continued. The smaller model (Qwen3.5-35B-A3B) did not: after launching
subagents it never ended its turn, so no
`<background-result kind="subagent">` result was ever delivered.
It polled with `glob`/`execute` and re-called `subagent` on the same running
session ID to "check progress". Because the orchestrator's `shell` is denied for
role separation, it tried to use the `execute` tool — OpenCode's Code Mode
JavaScript runtime, not a shell — as a Python/shell executor, producing
JavaScript syntax errors and placeholder expressions that returned `null`. The
run spun until it was stopped.

The static multi-agent configuration therefore requires (and now implements) two
things for smaller models:

1. **Permission-enforced role boundaries:** the orchestrator denies `shell`,
   `edit` and `execute` (Code Mode) on `*`; it coordinates, reads and delegates
   only, while all command execution and file changes go to the `developer` and
   `tester` subagents.
2. **An explicit subagent protocol in the orchestrator prompt:** after calling
   `subagent`, end the turn immediately with a short status and no further tool
   calls; do not poll or busy-wait (`glob`/`read`/`execute`); do not re-call
   `subagent` with the same `sessionID` to check progress (a follow-up joins the
   child's running session); the result arrives in a later turn as a
   `<background-result kind="subagent">` message; the orchestrator has no
   `shell`/`execute` and delegates command execution and edits.

**Takeaway:** smaller models need the background-subagent protocol stated
explicitly in the orchestrator prompt and role boundaries enforced by
permissions (not only by prompt) to participate in multi-agent orchestration;
the larger model needed neither.

## Evaluation Metrics

The exact same LLM-as-a-judge setup that was used to evaluate the single agent benchmark will be used. No changes must be made to the grading, it must be based on the identical setup as in the previous single-agent evaluation.

## Deliverables

- Extended open-source benchmark infrastructure
- Configurable single-agent and multi-agent architectures
- Reproducible experimental configurations and results
- Comparative performance and resource utilization analysis
- Technical report documenting methodology, findings, and limitations

## Strategic Objective

**Maximizing AI capabilities through intelligent system architecture rather than model scaling alone.**
