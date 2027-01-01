# V9 on 30 custom analytics tasks

All 30 generated models matched the separately written SQLite reference queries. The result covers explicit single-model contracts across two database datasets. The tasks and references were authored for this project. The subsequent [public reconstruction study](../public_models/results.md) measures performance on unfamiliar repositories.

| Input | Scheduled | Attempted | Graded | Exact outputs | Typed columns | Reference rows |
|---|---:|---:|---:|---:|---:|---:|
| Chinook | 15 | 15 | 15 | 15 | 44/44 | 2,771 |
| Northwind | 15 | 15 | 15 | 15 | 43/43 | 18,518 |
| Total | 30 | 30 | 30 | 30 | 87/87 | 21,289 |

All 30 changed the requested SQL file, compiled, ran and returned the exact ordered schema. There is no official upstream score. The 30 requests used 47,495 tokens at an estimated total model cost of $0.02051. Mean wall time was 11.64 seconds per task including rate-limit waits. The nearest-rank 95th percentile was 25.61 seconds.

| Metric | Target | Evidence |
|---|---:|---|
| Independently sourced dbt tasks | ≥30 across repositories | Open. Two external databases, 30 custom tasks |
| Strict correctness | ≥60% | 30/30 custom. Independent holdout pending |
| Schema coverage | ≥90% | 87/87 custom |
| Compilation | ≥95% | 30/30 custom |
| Execution | ≥90% | 30/30 custom |
| Recovery | ≥30% | Undefined on primary run. No first-pass failures |
| Regression | ≤5% | 0/30 initial successes lost. No repair invoked |
| Mean latency | <15 s | 11.64 s |
| Mean model cost | <$0.01 | $0.000684 |
| Offline tests | ≥100 | 116 passed |
| Package statement coverage | ≥85% | 1,760 of 2,035 statements (86.49%) |

## Repair diagnostic

All 10 scheduled fault cases were attempted and graded. The first proposals scored 0/10. After selective repair, 10/10 matched across 28 columns and 806 rows. The controlled recovery rate was 100%, above the 30% target. Regression is undefined here because no starting proposal was correct. The diagnostic used 11 provider requests and 17,727 tokens at an estimated $0.00730 total. Its mean duration of 15.15 seconds exceeded the 15-second target. These ten replays do not increase the sample size.

## Interpretation

The primary run contains no examples of a successful model being edited by repair. Neither the zero loss rate nor the controlled diagnostic establishes repair safety on ambiguous tasks. The earlier [repository reconstruction study](../lineage/results.md) measures a harder problem. Differences in task design prevent attributing a gain to V9. V1 remains the default.

[Method and reproduction](method.md) · [Primary records](results.json) · [Diagnostic records](faults.json) · [Frozen settings](../../configs/analytics_lock.json)
