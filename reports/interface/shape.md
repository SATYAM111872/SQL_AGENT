# Testing field expansion and staging types

[Interactive comparison](explorer.html) | [Development measurements](shape.json) | [Frozen replication](replication.json) | [Protocol](../../docs/shape_protocol.md) | [CLI and reproduction](../../docs/interface.md)

## Development replay on the original 40

**Both accuracy targets were met on development data.** The original [paired trial](results.md) identified 36 missing fields and 29 incorrect types. After inspecting those errors, we tested two local changes on the saved predictions. This is an in-sample result.

1. Expand simple, open projections when the model stages a source, builds a dimension or enriches a record. Preserve the base side of a join when field names overlap. Skip complex projections and explicit exact contracts.
2. For staging fields without declared types, apply common warehouse conventions such as narrower integers and UTC timestamps. Require nonempty observations and reversible values. A full, duplicate-sensitive comparison must preserve the previously projected records, including nulls. Such a check is specific to this input snapshot.

| Same 40 tasks | Strict | Exact schema | Typed fields | Missing / mistyped | Fixed / lost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen interface | 17 (42.5%) | 19 | 263/328 (80.18%) | 36 / 29 | N/A |
| Expand fields | 20 (50%) | 22 | 282/328 (85.98%) | 15 / 31 | 3 / 0 |
| Staging types | 24 (60%) | 29 | 284/328 (86.59%) | 36 / 8 | 7 / 0 |
| Both | 28 (70%) | 34 | 304/328 (92.68%) | 15 / 9 | 11 / 0 |

Every variant covered 40 scheduled, attempted, changed, compiled, executed and independently graded models. There is no official upstream credit. Each changed proposal was rebuilt in dbt, reusing identical builds between policies. The combined variant changed 17 prior predictions and retained all 17 earlier successes. The two sets can overlap. The combined pass took 128.41 summed task seconds including rebuilds, excluding initial generation and grading. Replays required zero additional model calls or tokens. This timing does not estimate end-to-end latency.

There were no surplus fields on this sample. Six outputs had the right schema but different rows. Six others still had missing or incorrectly typed fields. Three intermediate or fact models account for all 15 remaining omissions. A more complete schema can expose row discrepancies the grader previously could not compare.

## Frozen evaluation on 25 new models

The second study used all 25 eligible models from eight additional public repositories. The [locked policy](../../configs/shape_release.json) applied both local changes before a single dbt execution, without hosted repair. After inference closed, the grader reran the saved SQL without these two changes to isolate their joint effect. The comparison shares the same generation and preflight. No model was dropped.

| Measure | Before both changes | Frozen combined |
| --- | ---: | ---: |
| Scheduled / attempted / graded | 25 / 25 / 25 | 25 / 25 / 25 |
| Changed / compiled / executed | 25 / 25 / 25 | 25 / 25 / 25 |
| Independently confirmed | 5/25 (20.00%) | 7/25 (28.00%) |
| Exact schemas | 5/25 | 7/25 |
| Typed fields | 148/285 (51.93%) | 180/285 (63.16%) |
| Missing / extra / wrong types | 114 / 0 / 23 | 77 / 13 / 28 |

The changes fixed 2, lost 0 and retained 5 strict matches. Both versions missed 18. The official upstream score is inapplicable. The combined run used 14 requests and 32,041 tokens at an estimated $0.012414 total or $0.000497 per model. Tasks incurred full batch time including rate-limit waits. Mean latency was 11.58 s and median latency was 10.09 s. These measurements exclude the offline grading replay.

| Pinned public project | Strict | Typed fields |
| --- | ---: | ---: |
| [globalvision-dbt-challenge](https://github.com/JuanLoreiro/globalvision-dbt-challenge/tree/482b9196347c593fed26a6d0c584874c175faf68) | 0/1 | 7/9 |
| [sef-dbt-assignment](https://github.com/ShadowfaII/sef-dbt-assignment/tree/d0d863d59608ea76b481b72012026c4876dac995) | 0/1 | 6/9 |
| [Wholesale-inventory-analytics](https://github.com/aryaharsh5559/Wholesale-inventory-analytics/tree/6b0cbea37fcdf837694e9774369a14704809cb06) | 1/1 | 2/2 |
| [snowflake-dbt-analytics-platform](https://github.com/chinanu9a/snowflake-dbt-analytics-platform/tree/3d72184345aa92bbb3ae15039f28c7b8f6c1e13d) | 3/14 | 135/217 |
| [data_modelling_with_dbt](https://github.com/debisic/data_modelling_with_dbt/tree/e689b432def831087941b9923a912f9638075ddb) | 1/1 | 4/4 |
| [cfpb-powerbi](https://github.com/dummycodertech/cfpb-powerbi/tree/e3b804528617097e4ffe40c45f65d194bbd719b6) | 1/1 | 3/3 |
| [marketing-analytics-dbt](https://github.com/gracetseng-data/marketing-analytics-dbt/tree/5c21a7b583329e056f8d1965d7538316c0d6ce79) | 1/3 | 16/25 |
| [dbt-airflow-analytics-pipeline](https://github.com/roshanbhusal1020/dbt-airflow-analytics-pipeline/tree/956ee5ceabd987a65232d0e9d022f22f93f8e473) | 0/3 | 7/16 |

## How to interpret the gap

The combined policy met four operational targets on the new set. All 25 models compiled and ran, mean latency was below 15 seconds and estimated cost was below $0.01 per task. It missed the 60% strict and 90% typed field targets. On 25 tasks that translates to eight more strict matches and 77 additional correctly typed fields to reach both.

Both improvements came from `stg_events` and `stg_venues` in the largest project. That project supplied 14/25 models and 217/285 fields. Its four models `fct_orders`, `fct_sales_line_items`, `int_customer_orders` and `int_orders_aggregated` accounted for 58 of the 77 missing fields. The other projects together reached 4/11 strict and 45/68 typed fields. All 13 surplus fields appeared in three staging models from the same pipeline. Expanding fields can include attributes that a project deliberately drops.

Every remaining miss had a schema discrepancy. Under this grading rule, row equivalence is only tested after schema equality, so the number of hidden row errors is unknown. The next investigation should focus on reconstructing omitted measures and source-to-output mappings in aggregate and fact models. Simple attribute propagation cannot infer those business rules.

The new projects had a lower documentation threshold and a different mix of models. The development result is specific to the cases that informed these rules. The new study offers limited evidence for other projects. Both cohorts are now development data. Keep both options disabled by default.
