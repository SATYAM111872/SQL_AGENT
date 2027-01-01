# Schema-aware generation study

## Frozen external evaluation

**V6 reproduced 1 of 5 targets exactly (20%).** The pinned [dbt Labs Jaffle Shop DuckDB project](https://github.com/dbt-labs/jaffle_shop_duckdb/tree/20cc904370818ceab08cf19f8fd196e9e81def88) supplied the five models and raw data. The cohort rule included every model before project inspection. Each task withheld one SQL file and excluded downstream SQL. Input databases contained only three raw seed tables. Reference models ran separately. All predictions finished before scoring, with no repair or second attempts.

| Target | Compiled | Local checks | Matching typed fields | Strict | Finding |
|---|---|---|---:|---|---|
| customers | Yes | Failed | 0/7 | No | Join referenced a missing user_id column |
| orders | Yes | Passed | 9/9 | Yes | All 99 rows and their multiplicities matched |
| stg_customers | Skipped | Failed | 0/3 | No | Undeclared main.raw_customers source |
| stg_orders | Yes | Passed | 2/4 | No | Two missing columns despite equal row counts |
| stg_payments | Yes | Passed | 2/4 | No | Two missing columns despite equal row counts |

Five tasks were scheduled, attempted and independently graded. Spider2 upstream credit does not apply. Four reached compilation and all four compiled. Three executed successfully and passed local checks. Typed coverage was 13/27 (48.15%). One complete schema and one complete row multiset matched. The same result for orders was independently checked using a Python multiset over all 99 rows. Five requests used 6,794 tokens at an estimated USD 0.003385. Solver time totalled 40.31 seconds, averaging 8.06 seconds.

The external environment used dbt-core 1.11.17 and dbt-duckdb 1.11.1 because the project rejected dbt 1.10.15 before inference. Both sides used this same compatible environment with DuckDB 1.4.3. The model policy and task selection remained frozen. The [external record](fresh.json) contains every result. The [cohort rule](../../configs/fresh_cohort.json) and [environment lock](../../configs/fresh_requirements.txt) document reproduction.

This custom study used one public teaching project. The tasks share upstream models and are correlated. Public examples may be familiar to the provider through training. An exact match on this input does not establish correctness under other data distributions. This cohort is now spent for future selection purposes. No new policy was tuned to these outcomes.

## Development results

V6 produced the first strict match in this development comparison on maturity001. Its explicit projection eliminated the extra fields that prevented an exact match under V5. Upstream credits stayed at two because the grader already accepted that task. The other V6 credit, lever001, covered only 22 of 27 expected typed columns.

Each policy scheduled nine Spider2-DBT development tasks, attempted eight and received eight grades. The mirrored data lacked biketheft001. All previously inspected and allocated Spider2 IDs count as development. No result here estimates accuracy on untouched Spider2 tasks.

| Policy | Strict | Upstream | Exact schema | Typed fields | Compiled | Local pass | Mean s | Calls | Tokens | USD est. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V5 frozen V1 | 0/8 | 2/8 | 0/8 | 49/456 | 6/8 | 2/8 | 15.26 | 8 | 64,689 | 0.024970 |
| V6 contract | 1/8 | 2/8 | 1/8 | 108/456 | 8/8 | 4/8 | 15.48 | 8 | 64,715 | 0.028051 |
| V7 dependency context | 1/8 | 1/8 | 1/8 | 35/456 | 8/8 | 1/8 | 16.55 | 8 | 69,484 | 0.027527 |
| V8 validation | 1/8 | 1/8 | 1/8 | 35/456 | 8/8 | 1/8 | 16.63 | 8 | 69,484 | 0.027527 |
| V9 selective repair | 1/8 | 1/8 | 1/8 | 73/456 | 8/8 | 2/8 | 24.40 | 14 | 130,248 | 0.051025 |

The typed field count weights wide models heavily. sap001 accounts for 206 of 456 fields and failed to materialize its targets under every policy. The count permits partial credit for executed models even when another model or test fails. Exact schema requires every expected column and type, with no extras. Strict success also compares complete row multisets and requires passing checks, changed execution and a positive upstream grade over a zero starting control.

V7 and V8 are measured from V9's shared first generation, before and after validation. V7 timing removes the observed validation duration. V8's checks only ran after the ordinary dbt checks passed, limiting the evidence for validation. V9 added six calls, recovered execution on analytics_engineering001 and local checks on salesforce001, and gained or lost no strict matches or upstream credits. Its local recovery on salesforce001 coincided with a drop from six matching fields to three. Additional dependency context did not improve strict accuracy over V6.

The three actual hosted trajectories used 30 requests and 259,652 reported tokens at an estimated USD 0.104046. Their timings include concurrent local work. The comparison is small and correlated. Only one task matched strictly. One observation per policy cannot establish a reliable improvement.

**Selection.** The predeclared rule maximizes strict count and breaks ties by fewer calls then lower version number. V6 was frozen for the separate evaluation. The general CLI default remains V1 and automatic repair remains off.

[Per-task measurements](study.json) · [Repair pairs](repair/repair_pairs.json) · [Frozen policy](../../configs/contract_release.json) · [Protocol and commands](../../docs/contracts.md)
