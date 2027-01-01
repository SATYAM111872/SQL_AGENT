# One proposal per dbt model

**The combined workflow matched 14 of 35 prospective tasks (40.00%), compared with 12 of 35 (34.29%) for the first-proposal control.** Typed field coverage rose from 69.86% to 74.82%. Both policies stayed under 15 seconds on average. The 60% strict and 90% typed coverage gates failed. The new command remains optional and V1 remains the general default.

[Interactive explorer](explorer.html) | [Protocol](../../docs/planning_protocol.md) | [Sources and reproduction](../../docs/planning.md) | [Prospective pairs](holdout.json) | [Development pairs](dev.json)

## What changed

* **A** generated one proposal using the existing grounded prompt.
* **B** supplied downstream SQL field requirements and supported dbt tests before generation.
* **C** reused A and checked casts to explicitly declared types.
* **D** reused B and applied the same cast procedure.

A and B are separate Gemini 3.1 Flash-Lite generations at temperature zero. C and D share those exact responses, with no extra model calls. A cast requires a successful local rebuild and complete row equality after reversing the cast. The checks apply to the current snapshot. A reversible conversion alone cannot establish the intended type.

The primary comparison was D against A. Alternating which request ran first on each prospective task reduced ordering bias. Each task has one pair. The prompt comparison includes generation variability, while the cast comparison holds generated SQL fixed. All seven contributing repositories were new to this evaluation. The projects are public, so prior exposure in model training is unknown. The cohort was held out until this run and must be treated as development data from now on.

## Prospective comparison

Each arm has **35 scheduled, 35 attempted, 35 graded**. Upstream credit is unavailable for these adapted tasks. Strict counts are independently confirmed against the full reference schema and duplicate-sensitive row multiset. The two generations required 70 HTTP requests in total. Adding the rows of the cost table would double-count shared responses. Costs use configured list prices for recorded tokens. Time includes quota waits, local execution and rejected work. Other tests ran concurrently on this machine.

| Policy | Strict | Exact schemas | Typed fields | Missing | Extra | Wrong type | Changed | Compiled | Ran |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 12/35 (34.29%) | 16 | 197/282 (69.86%) | 74 | 29 | 11 | 35 | 33 | 32 |
| B | 13/35 (37.14%) | 18 | 207/282 (73.40%) | 63 | 29 | 12 | 35 | 34 | 33 |
| C | 13/35 (37.14%) | 19 | 201/282 (71.28%) | 74 | 29 | 7 | 35 | 33 | 32 |
| D | 14/35 (40.00%) | 21 | 211/282 (74.82%) | 63 | 29 | 8 | 35 | 34 | 33 |

| Comparison | Fixed | Lost | Retained | Both missed | Net strict | Net typed fields |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A to B | 2 | 1 | 11 | 21 | +1 | +10 |
| C to D | 2 | 1 | 12 | 20 | +1 | +10 |
| A to C | 1 | 0 | 12 | 22 | +1 | +4 |
| B to D | 1 | 0 | 13 | 21 | +1 | +4 |
| A to D | 3 | 1 | 11 | 20 | +2 | +14 |

| Policy | HTTP requests | Tokens | Estimated USD | Mean seconds | Median seconds | Verified casts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 35 | 72,000 | 0.029521 | 11.88 | 10.78 | - |
| B | 35 | 78,714 | 0.031551 | 11.94 | 11.02 | - |
| C | 35 | 72,000 | 0.029521 | 12.52 | 10.98 | 4 |
| D | 35 | 78,714 | 0.031551 | 12.58 | 11.84 | 4 |

### Sensitivity to repository mix

| Project | Tasks | A strict | D strict | D typed fields | Fixed | Lost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| brewcraft-analytics-warehouse | 6 | 1 | 2 | 32/38 | 1 | 0 |
| takeHomeAssessment-dataEngineer | 4 | 0 | 0 | 10/56 | 0 | 0 |
| dbt-airlines-pipeline | 6 | 5 | 4 | 48/52 | 0 | 1 |
| ifq719-assignment2-dbt-streamlit | 1 | 0 | 0 | 16/16 | 0 | 0 |
| saas-revenue-dbt | 9 | 4 | 5 | 62/66 | 1 | 0 |
| ai-readiness-observatory | 4 | 1 | 1 | 15/19 | 0 | 0 |
| invoice-ledger | 5 | 1 | 2 | 28/35 | 1 | 0 |

### What worked and what failed

The planner found consumer fields on 27 tasks, additional undocumented fields on 11 and supported column tests on 34. The planned proposal recovered execution on `int_account_months` and returned all nine fields on `int_invoice_payments`, where the control returned three. It lost `fact_flights` by omitting origin and destination city and state. Downstream consumers identify a minimum projection, and can omit useful attributes.

Four verified casts across three models eliminated four B type errors. They yielded one additional strict match on `stg_products`. All six models with published scalar types came from one project. All eight remaining mismatches in D were undeclared. The [error breakdown](holdout_errors.json) groups mismatches by generated and expected type for evaluation only.

Of the 21 misses in D, two failed execution, eight returned the wrong set of names, four had matching names with incorrect types and seven had matching schemas but incorrect rows. Four of those seven even had matching row counts. In one project `stg_events` failed during execution and alone accounts for 33 of the 63 missing fields. `stg_orders` failed compilation. Both remain in the denominator.

Three gains and one loss among 35 paired tasks are limited evidence. Models share project conventions and data. There was no prospective run of the historical reviewer, so the new result cannot measure an improvement over that reviewer on unseen tasks.

## Development on 47 tasks

Every policy has 47 scheduled, 47 attempted and 47 graded tasks. The reviewer is shown as R. It includes the archived generation, targeted repairs and reviewer requests. The direct comparison between A and B uses the original first proposals for A. These runs occurred at different times.

| Policy | Strict | Exact schemas | Typed fields | Missing | Extra | Wrong type | Changed | Compiled | Ran |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 13/47 (27.66%) | 15 | 283/418 (67.70%) | 103 | 29 | 32 | 47 | 47 | 45 |
| B | 16/47 (34.04%) | 19 | 314/418 (75.12%) | 66 | 15 | 38 | 47 | 47 | 46 |
| C | 14/47 (29.79%) | 16 | 284/418 (67.94%) | 103 | 29 | 31 | 47 | 47 | 45 |
| D | 17/47 (36.17%) | 20 | 315/418 (75.36%) | 66 | 15 | 37 | 47 | 47 | 46 |
| R | 19/47 (40.43%) | 22 | 324/418 (77.51%) | 58 | 18 | 36 | 47 | 47 | 46 |

| Comparison | Fixed | Lost | Retained | Both missed | Net strict | Net typed fields |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A to B | 4 | 1 | 12 | 30 | +3 | +31 |
| C to D | 4 | 1 | 13 | 29 | +3 | +31 |
| A to C | 1 | 0 | 13 | 33 | +1 | +1 |
| B to D | 1 | 0 | 16 | 30 | +1 | +1 |
| A to D | 5 | 1 | 12 | 29 | +4 | +32 |
| R to D | 0 | 2 | 17 | 28 | -2 | -9 |

| Policy | HTTP requests | Tokens | Estimated USD | Mean seconds | Median seconds | Verified casts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 48 | 113,320 | 0.046129 | 12.38 | 9.34 | - |
| B | 49 | 123,194 | 0.048960 | 12.26 | 10.09 | - |
| C | 48 | 113,320 | 0.046129 | 12.69 | 9.53 | 1 |
| D | 49 | 123,194 | 0.048960 | 12.56 | 10.19 | 1 |
| R | 70 | 154,879 | 0.065021 | 17.46 | 17.78 | - |

The planner found additional output names on 21 tasks and column tests on 43. Compared with A, B had 37 fewer missing columns and 14 fewer extras, but six more type errors. A verified cast to the declared DATE type for `dim_date.week_start` recovered one task with either generator.

The combined workflow retained 12 of 13 A successes, gained five and lost `stg_plans`. Against R it retained 17, lost `stg_plans` and `stg_app__events`, and gained none. D used 30% fewer requests and 28.1% less mean wall time than R. It had two fewer strict matches. This comparison includes different generation prompts and repair policies, so it cannot isolate the time saved by removing repairs alone.

### Why a blanket cast was rejected

Among D's 30 misses, one failed execution, 16 had missing or extra names, 10 had matching names but incorrect types, and three had matching schemas with different rows. Type mismatches can coexist with missing fields. All 37 type mismatches involved undeclared fields. In 20 cases the generated field was BIGINT and the reference was INTEGER.

An exploratory [development simulation](dev_narrowing.json) narrowed every undeclared BIGINT that could round-trip through INTEGER on the supplied data. Across 22 models, it changed 46 fields, corrected 20 and broke 17 previously correct ones. One task became a match and four stopped matching. The simulation only changed disposable result copies. Its outcomes are excluded from the registered policies. Range checks alone cannot infer type intent.

## Next experiment

1. On development, resolve the two execution failures and test complete role-specific projections when the same dimension is joined twice. Guard against emitting unrequested lookup columns.
2. Use available key, grain and filter evidence to check duplicates and join expansion before proposing any repair. Compare row-level gains and regressions on the seven schema matches that missed on contents. Never use reference rows as generation input.
3. Freeze any revised policy and compare it with both the single-proposal control and earlier reviewer on different repositories. Include projects with explicit types and partial declarations. Report latency, strict matches and regressions per repository.
