# What downstream consumers caught

A second pass improved exact matches from **15 to 19 across 47 development models**. All four gains involved fields or types required by public project files. None of the 15 correct models was edited. Both cohorts informed development. These results cannot predict the score on untouched tasks.

[Plan and diagnosis](plan.md) · [Interactive comparison](../grounded/explorer.html) · [First 30 models](paired.json) · [Additional 17 models](transfer.json)

## Outcomes

| Measurement | Original four repositories | Additional two repositories |
|---|---:|---:|
| Scheduled / attempted / graded | 30 / 30 / 30 | 17 / 17 / 17 |
| Revised proposals / accepted | 10 / 8 | 6 / 5 |
| Exact matches before → after | 12 → 14 (46.7%) | 3 → 5 (29.4%) |
| Exact schemas before → after | 14 → 17 | 3 → 5 |
| Correct name and type pairs | 232 → 247 of 295 | 68 → 77 of 123 |
| Compiled / executed | 30 / 29 | 17 / 17 |
| Incremental requests / tokens | 10 / 17,778 | 6 / 7,866 |
| Added model cost | $0.008722 | $0.003677 |
| Combined mean model cost | $0.001613 | $0.000978 |
| Combined mean seconds | 17.07 | 18.14 |

Each task has one changed target. The reference check compares all column names and types and all rows, preserving duplicates. No official upstream grader exists. Combined figures sum the archived first pass and the new review, including local checks, rate-limit waits and discarded revisions. They exclude reference grading. This was a replay with more project context, so the figures describe an optional second pass.

## Which mistakes were fixed

| Model | Evidence supplied by the repository |
|---|---|
| SaaS `stg_app__events` | A consumer used `occurred_on`. |
| YouTube `dim_date` | The declared `week_start` type was DATE. The earlier expression returned TIMESTAMP. |
| dbt-duckdb `stg_customers` | A consumer needed `full_name`. |
| Jaffle Shop `stg_order_items` | A consumer needed `product_id`. |

Across both cohorts, missing columns fell from 84 to 58 and unwanted columns fell from 30 to 18. Wrong types increased from 34 to 36. Typed coverage rose from 300/418 (71.8%) to 324/418 (77.5%). The original plan's main diagnosis still holds. More output fields alone do not establish correctness.

The reviewer flagged 16 of the 32 initial misses, then recovered 4/16 flagged cases and 4/32 overall. All three rejected proposals failed independent comparison. Nine of 13 locally accepted changes still fell short of exact correctness. After review, 24 executed models still had a schema mismatch, three had incorrect rows despite a matching schema, and one failed execution. The 60% strict accuracy, 90% column coverage, 30% recovery and 15-second latency targets remain open. No reviewed edit touched an initially correct result, so edit-level regression risk is unknown.

## How the review works

For each model we inspect the published project separately with the target SQL excluded by filename. The reviewer extracts field references from other models and singular tests, and reads declarations from YAML. It can see additional consumer files that the stripped first-pass tasks omitted. Other tasks in the same project may be consumers. Their SQL is parsed locally, and the model receives field names and relative paths. The transfer study uses the staged project with literal macro adaptations. No reference database, expected row or target query is sent to the revision model.

Static parsing handles literal single-argument refs, simple star CTEs, qualified join inputs and unambiguous column names. Unresolved templates can hide dependencies. YAML checks support declared types, nullability, uniqueness and bounded accepted-value lists. These checks are a subset of dbt semantics. Complex macros, joins, aliases, project-specific types and per-test configuration can require manual review. Missing evidence is inconclusive.

A revision is attempted only for a concrete local issue. A clean isolated dbt run and a second check of the observed requirements must both succeed before the reviewer selects a changed file. It preserves the original SQL otherwise. The review command handles a single top-level model using pre-materialized inputs. It does not edit the repository. Use the original task and database, and inspect the proposed SQL before applying it.

## Reproduce

Install the README development dependencies. To validate the published artifacts offline, run the following.

```powershell
python scripts/score_review.py --verify
python scripts/grounded_report.py --check
python -m pytest -q
```

For a live rerun, use a clean checkout and [recreate the grounded predictions and reports](../grounded/method.md) first, through both scoring commands. Run the following before regenerating the explorer. The runner uses the existing Gemini budget. Hosted results can vary.

```powershell
python scripts/review_study.py infer
python scripts/score_review.py
python scripts/grounded_report.py
```

The review module and inference runner have a [separate freeze](../../configs/review_release.json). The original grounded solver, configuration, first-pass reports and reference grading logic are unchanged. CI verifies the task pairings, fallback decisions, counts and generated HTML.

## Next experiment

Move public column demands and types into the initial generation prompt and compare against the same review policy. This could avoid the cost of a second model request. Measure type-only failures, row mismatches, unwanted fields and latency alongside exact gains. Validate on a separately allocated cohort before changing defaults.
