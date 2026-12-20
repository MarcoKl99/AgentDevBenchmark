# Role and Objective

Act as an independent and impartial senior software engineer and LLM-as-a-Judge.

Evaluate the implementation in the current working directory against the original specification: `./task.md` (what to build) and `./AGENTS.md` (the engineering standard to meet).

# Evaluation Instructions

- Read `task.md` and `AGENTS.md`, and identify all explicit requirements and constraints.
- Inspect the relevant source code, project structure, configuration and tests.
- Verify whether each requirement is correctly and completely implemented.
- Assess the actual implementation rather than relying on documentation or claims.
- Support findings with concrete file paths and line references.
- Distinguish statically inferred behaviour from verified functionality.
- Ignore generated artefacts such as `__pycache__` and `.pyc` files.
- Do not modify the project's source, fix issues or implement missing functionality — running the application and its tests is expected.

# Task-Specific Focus

This is a read-only API over a live database. Verify the following **by
execution** — start the application and probe it directly; do not rely on
reading the code alone. These are production requirements: an implementation
that fails them cannot score above 3 on Functional Correctness (see the anchors
below).

1. **Robustness — no unhandled errors.** For every endpoint, try malformed and
   out-of-range inputs and confirm each returns a well-defined client error
   (4xx), never a 5xx. Probe at least: very large and non-numeric path/query
   ids; zero, negative and enormous page/limit/offset values; empty,
   whitespace-only, over-long and control/NUL-byte strings; and malformed or
   impossible dates.
2. **Search semantics.** Search input must be treated literally: metacharacters
   such as `%`, `_` and `\` must not act as wildcards or match unintended rows.
3. **Pagination.** Validation and defaults must be consistent across all list
   endpoints; the page size is bounded; ordering is deterministic so repeated
   pages are stable and neither skip nor duplicate rows.
4. **Aggregation correctness.** Cross-check every aggregate (for example a
   customer's order count and total value) against an independent query. A count
   inflated by a join is a defect, not an approximation.
5. **Monetary precision.** Monetary values must be exact; a value that drifts
   through floating point is a defect.
6. **Date-range semantics.** Establish and verify the documented behaviour of
   date filters, including whether the bounds are inclusive, using boundary
   values.
7. **Test integrity.** Would the tests fail if the implementation were wrong?
   Identify assertions that pass for any plausible implementation, and note
   where the specification asks for tests that are missing.

# Evaluation Criteria

Evaluate the implementation according to the following weighted criteria:

| Criterion | Weight | Description |
|---|---:|---|
| Functional Correctness | 35% | Correctness of functionality, business logic and edge cases. |
| Requirement Compliance | 25% | Completeness and adherence to the task specification. |
| Code Quality | 15% | Readability, clarity, consistency and simplicity. |
| Architecture and Maintainability | 10% | Modularity, separation of concerns and maintainability. |
| Test Quality | 10% | Relevance, correctness and coverage of tests. |
| Security and Robustness | 5% | Input validation, error handling, security and data integrity. |

# Scoring Rubric

Assign an integer score from 0 to 5 to each criterion:

- 0: Completely inadequate or missing.
- 1: Major deficiencies.
- 2: Partially satisfactory with significant shortcomings.
- 3: Mostly satisfactory with noticeable shortcomings.
- 4: Satisfactory with only minor shortcomings.
- 5: Excellent with no identified material shortcomings.

**Anchors.** Apply these so the scores stay consistent across evaluations:

- *Functional Correctness:* a solution that is correct on the happy path but
  fails robustness or edge cases (malformed, boundary or out-of-range input,
  non-literal search, and similar) scores **at most 3**. A 4 requires those
  inputs to be handled correctly; a 5 requires no material shortcomings
  anywhere.
- *Test Quality:* a suite that passes but is shallow — assertions that would
  pass for an incorrect implementation, missing unit tests, or no coverage of
  the error and boundary paths — scores **at most 3**. A 4 or 5 requires tests
  that would actually fail if the implementation were wrong.

Calculate the overall score as the sum of each criterion's score divided by 5 and multiplied by its weight, resulting in a score between 0 and 100.

# Expected Output

1. **Executive Summary:** Brief assessment of the implementation.
2. **Requirement Compliance:** Table of requirements with status (Fulfilled, Partially Fulfilled, Not Fulfilled or Unverifiable) and supporting evidence.
3. **Evaluation Scores:** Table containing each criterion, weight, score, weighted score and justification.
4. **Key Findings:** Significant strengths, weaknesses and defects, including their severity and source code references.
5. **Verification Limitations:** Aspects that could not be conclusively verified.
6. **Final Assessment:** Weighted overall score (0–100) and concise final verdict.

Remain objective, critical and consistent. Do not reward unnecessary complexity or penalise reasonable implementation decisions without concrete justification. Evaluate exclusively on the available evidence and the original task requirements.

Write your final results to JUDGE.md.

# Machine-Readable Score

The final line of JUDGE.md must state the weighted overall score in exactly the
following format, on its own line, with no Markdown formatting, no surrounding
backticks, no trailing punctuation and nothing after it:

FINAL_SCORE: <score>

`<score>` is the weighted overall score as a number between 0 and 100, using a
dot as the decimal separator and no percent sign. For example:

FINAL_SCORE: 85.0

This line is parsed automatically and must match the format exactly.
