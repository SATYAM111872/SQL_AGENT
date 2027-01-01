# Improvement plan for the SQL agent

## Goal

Improve complete typed outputs and row equality without increasing the number of model calls per task. Keep the ordinary V1 default and refine the existing V6 contract pipeline. All previously used examples, including Jaffle Shop, are development data.

## Steps

1. Diagnose incomplete projections and invalid references. Record the existing V6 baseline and distinguish tested columns from an enforced schema.
2. Build a source map from project SQL and accessible input schemas. Include exact seed and source calls, model output names after renaming, and shared join keys. Avoid guessing unresolved dependencies or looking up reference outputs.
3. Improve generation and deterministic checks. Preserve ordinary staging fields where YAML is partial, respect explicit projections and enforced contracts, and expose the plan offline.
4. Compare the revised single-pass V6 with saved V6 results on the same five Jaffle Shop tasks and eight available Spider2 development tasks. Use identical original inputs and the original graders. Report typed coverage, complete matches, regressions, cost and latency separately.
5. Add regression tests and publish the verified implementation, documentation and sanitized results. Keep private traces and databases out of Git. Preserve the original release and its hashes for reproduction.

## Decision rule

Compare strict matches first. Inspect per-task regressions and incomplete outputs even when aggregate results improve. Do not promote an experimental policy to the general default based on these reused tasks. No repair calls, new agent versions or new holdout claims are planned.

## Outcome

Steps 1 through 5 implemented. The first development run showed that additional context could evict useful evidence. A budget guard and matched second run restored the original Spider2 typed field count. The [full comparison](reports/lineage/results.md) records both trials, all five reconstruction outcomes and the remaining limitations.
