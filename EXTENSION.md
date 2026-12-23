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
