# Public dbt reconstruction results

**7 of 30 models matched their references on the frozen first pass (23.3%).** The experiment used externally authored SQL, fixtures and documentation from four repositories. The benchmark tasks were constructed locally. None of these 30 tasks should be treated as fresh again.

## Frozen V6 first pass

All 30 scheduled tasks were attempted and graded. All 30 changed the requested SQL file. No upstream grader exists for these tasks. Seven outputs independently matched every named column, type and row including duplicates.

| Repository | Scheduled | Compiled | Executed | Exact schema | Strict | Typed columns |
|---|---:|---:|---:|---:|---:|---:|
| Healthcare claims | 11 | 11 | 11 | 5 | 5 | 144/164 |
| SaaS analytics | 9 | 9 | 9 | 0 | 0 | 23/68 |
| YouTube analytics | 7 | 7 | 5 | 3 | 2 | 26/44 |
| Revenue operations | 3 | 3 | 3 | 0 | 0 | 11/19 |
| Total | 30 | 30 | 28 | 8 | 7 | 204/295 |

| Target | Observed | Assessment |
|---|---:|---|
| 30 models across multiple repositories | 30 from 4 | Met |
| ≥60% strict correctness | 23.3% | Missed |
| ≥90% column coverage | 69.2% | Missed |
| ≥95% compilation | 100% | Met |
| ≥90% execution | 93.3% | Met |
| Mean latency below 15 s | 11.60 s | Met |
| Mean model cost below $0.01 | $0.001061 | Met |
| ≥100 offline tests | 132 passed | Met |
| ≥85% package statement coverage | 86.58% | Met |

The 30 requests used 78,859 tokens and an estimated $0.031825. Reference outputs contained 284,577 rows in total. These are evaluation denominators, not counts of correct rows. Correcting the dbt decimal expansion in two references changed neither strict verdict.

## Failure analysis

Of the 23 misses, two models failed at runtime, 20 executed with a schema mismatch, and one matched the schema but returned different data (`dim_category`). The two failed executions account for 15 missing fields. Among the 28 executed outputs, 50 required fields were absent, 26 had the wrong type and three extra columns were emitted. Completing projections where upstream documentation covers only a subset of columns is the largest opportunity. A perfect score on [explicit custom contracts](../analytics/results.md) did not predict performance here.

## Selective repair

All experiments below reuse tasks. No initial success was counted as a recovered failure.

| Experiment | Scheduled / attempted / graded | Strict before → after | Mean seconds | Mean model cost |
|---|---|---|---:|---:|
| Public execution failures | 2 / 2 / 2 | 0/2 → 1/2 | 13.64 | $0.001305 |
| Custom injected SQL faults | 10 / 10 / 10 | 0/10 → 10/10 | 12.83 | $0.000717 |
| Custom view-to-table repairs | 30 / 30 / 30 | 30/30 → 30/30 | 12.13 | $0.000720 |

**Public development follow-up.** Both failures executed after repair. The channel dimension matched. Daily video metrics still had six incorrect column types. This is 1/2 recovery among targeted execution failures and 1/23 across all first-pass misses. Combining the two repaired candidates with untouched predictions gives 8/30 strict, 30/30 executed and 213/295 typed columns on development data. The small targeted sample cannot establish a general 30% recovery rate.

**Controlled diagnostics.** Preflight reduced measured mean time for the same ten injected faults from 15.15 to 12.83 seconds with 10/10 strict recovery. Quota timing also varied. All 30 correct queries received real materialization repairs and produced physical tables. Zero of 30 lost correctness, within the 5% target for this probe. Only two edits changed the SQL body. This small, narrow sample leaves general regression risk uncertain. V1 remains the default.

[Method and source links](method.md) · [First pass](results.json) · [Public retries](retry.json) · [Injected faults](faults.json) · [Materialization repairs](views.json)
