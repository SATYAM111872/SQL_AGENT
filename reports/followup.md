# SQL agent follow-up audit

1 January 2027

**Three of 56 held-out attempts met the completion criteria (5.36%).** The frozen run still has 8 credits among 52 graded predictions. On eight paired development examples, repair changed one observed execution failure to a successful run and gained no evaluator credit.

## Starting-database controls

The [frozen evaluation](final_report.md) used the pinned Spider2-DBT evaluator on Harbor's mirrored files. Three of 59 scheduled held-out inputs were missing, four failed staging, and 52 produced predictions. Nine passed local checks. The following controls were run after inference. No scores, diagnostic data from expected databases or reference rows went into generation.

| Task | Prediction | Starting DB | Empty DB | Checked tables | Selected row multisets matched |
| --- | ---: | ---: | ---: | ---: | --- |
| divvy001 | 1 | 1 | 0 | 2 | Yes |
| mrr001 | 1 | 1 | 0 | 1 | Yes |
| mrr002 | 1 | 1 | 0 | 1 | Yes |
| retail001 | 1 | 1 | 0 | 1 | Yes |
| quickbooks003 | 1 | 1 | 0 | 2 | Yes |

The [audit](unchanged_audit.json) verifies byte identity of these predictions to their inputs. Each untouched input and each empty control was passed through the unmodified evaluator. The evaluator compares selected database content and does not require a transformation. Its column comparisons alone could miss row associations. As a separate check, a bidirectional DuckDB EXCEPT ALL on the same named columns found matching values and duplicate counts across all seven tables. Six full schemas matched. On mrr002 the selected types differed and DuckDB compared values using common types. For divvy001 even the complete starting and expected files were identical.

These five inputs already satisfy the measured conditions on the mirror. Crediting them overstates agent contribution. The empty controls provide no evidence of unconditional acceptance. The audit cannot establish whether the original Drive assets share this issue.

On **marketo001, qualtrics001 and tickit001**, starting databases scored zero and predictions scored one. Each had a changed SQL model that ran successfully, a changed database and passing local checks. The [task records](task_results.jsonl) retain the independent outcomes. This operational definition does not prove all requested semantics or establish which edit caused a gain.

## Dependency and SQL compatibility

Replayed 29 original V1 proposals from the private ledger in disposable copies. The [replay](rejected_proposals.json) used static validation followed by dbt compile where possible. No model was called, no new transformations were materialized, and no held-out score was replaced.

| Historical failure | Cases | Cleared static checks | Compiled | Blocked statically | Failed compilation |
| --- | ---: | ---: | ---: | ---: | ---: |
| SQL or Jinja validation | 14 | 9 | 7 | 5 | 2 |
| Reference resolution, including dbt errors | 15 | 7 | 3 | 8 | 4 |
| Total | 29 | 16 | 10 | 13 | 6 |

- A package-aware index, nested literal references, configured aliases and pre-existing input bindings enabled compilation on nba001, workday001 and workday002. An ambiguous or nonexistent reference still fails. The agent has no general way to infer the intended model from an invented name.
- Both app_reporting proposals used explicit relation unions and grouping. asana001, intercom001, twilio001 and xero_new002 used project variables or conditional branches. xero_new001 used a surrogate key macro. All seven compiled. A successful dbt compile still leaves column binding, execution and correctness untested.
- The two additional static passes in the SQL group used the legacy surrogate_key macro and failed compilation. Dynamic prefix discovery on quickbooks001 and a data-driven pivot on airport001 remain outside the supported template subset. Unrestricted execution of project code would require stronger isolation.

## Four staging refusals

The [workspace audit](workspace_audit.json) used fresh copies and dbt parse only. The three F1 projects contained nested seed hooks. The runner omits those hooks in the copy and never runs seeds. Each copy received 14 ephemeral bindings for previously referenced base tables present in main. Declared outputs are excluded, even if identically named tables exist. The synthea description contained ordinary medical prose matching a blocked function pattern. Templated descriptions and model hooks still receive safety checks.

| Task | Staged | Parsed | Remaining dependency |
| --- | --- | --- | --- |
| f1001 | Yes | No | finishes_by_driver |
| f1002 | Yes | Yes | None during parse |
| f1003 | Yes | No | stg_f1_dataset__drivers |
| synthea001 | Yes | Yes | None during parse |

The two unresolved declarations require actual model implementations. No placeholders were added. Staging or parsing gives no task credit.

## Does repair help on more development tasks?

Run 04b7aa226714 used Gemini 3.1 Flash-Lite with temperature zero and up to three V2 repairs. Eight of nine scheduled development inputs were available. biketheft001 was missing. The [paired records](repair_dev/repair_pairs.json) compare saved first candidates with final selected candidates from the same trajectory. Identical files share one grade. This design holds initial generation constant and does not measure a fresh independent V1 run. The later expansion of input discovery to YAML refs and physical identifiers was outside this development run.

| Outcome | First candidate | With repair and selection |
| --- | ---: | ---: |
| Graded | 8 | 8 |
| Upstream credit | 2 | 2 |
| Passed local checks | 1 | 1 |
| Confirmed completions | 1 | 1 |
| Requests | 8 | 21 |
| Aggregate solver seconds | 130.28 | 252.53 |
| Mean seconds per task | 16.29 | 31.57 |
| Estimated USD | 0.023292 | 0.061947 |

Six tasks entered repair. Among four pairs with execution observed on both sides, analytics_engineering001 progressed to a successful dbt run but still failed tests. Neither side gained or lost any upstream credit across eight pairs. maturity001 met all criteria and salesforce001 received unchanged credit on both sides. The paired grade comparison has zero discordant pairs. This leaves little information about either improvement potential or regression risk.

**Decision.** Keep V1 as a provisional low-cost default and expose V2 as an option. The sample cannot establish general superiority. A larger independent sample would be needed to validate the revised pipeline. The historical held-out tasks have now been used for diagnostics.

## Accounting and reproduction

The [original experiments](cost_analysis.md) used 85 calls and 496,198 tokens. The [expanded study](repair_dev/experiments.json) added 21 calls, 167,747 input tokens and 13,340 output tokens. The first eight calls are included in those 21. Across the two sets there were 106 calls, 677,285 tokens and USD 0.24904625 in estimated standard-rate cost. No hosted request failed. The scripts for controls and replays are offline. See the [reproduction instructions](../README.md#reproduce-the-attribution-and-repair-studies) and [metric definitions](../docs/metrics.md).
