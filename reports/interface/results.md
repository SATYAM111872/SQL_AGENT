# Planning output fields on 40 documented dbt models

The frozen interface policy matched **17 of 40 models** compared with **15 of 40** for the profiling baseline. Both ran every model. The new policy met the compile, execution, cost and mean latency targets. It fell seven tasks short of 60% strict accuracy and 33 fields short of 90% typed coverage. All 40 tasks now count as development data.

[Interactive comparison](explorer.html) | [Measurements](results.json) | [Stage replays](effects.json) | [Protocol](../../docs/interface_protocol.md) | [CLI and reproduction](../../docs/interface.md)

See the [subsequent development replays and fresh replication](shape.md) for the effect of expanding simple projections and applying staging type conventions.

## What changed

A review of 145 previous development tasks found 88 failures. Of those, 43 had missing or extra names, 26 had type discrepancies alone, 16 had an exact schema with incorrect rows and three failed to run. The new planner maps published and downstream fields to inputs, estimates key uniqueness and includes join roles and input documentation before requesting SQL. A preflight pass checks candidate fields and selected tests against local data before deciding whether to request a revision.

Two successive probes on four previously seen cases each yielded zero strict matches. After adding base field requirements for repeated dimension roles, a two-task probe recovered all 22 flight fields and the correct rows. The order model still had wrong rows. These probes informed development and are excluded from the following comparison.

## Prospective results

The profiling control uses the previous profiling prompt's first proposal. It is separate from the repository-wide V1 default. The policies received identical pairs of models with alternating order across 20 batches. Both completed before independent grading. The selection policy used project evidence and staged physical inputs. The grader separately checked the named DuckDB types and every row in both directions with duplicate counts preserved. A changed model and successful dbt build are required for strict credit.

| Measure | Profiling | Interface |
| --- | ---: | ---: |
| Scheduled / attempted / graded | 40 / 40 / 40 | 40 / 40 / 40 |
| Changed / compiled / executed | 40 / 40 / 40 | 40 / 40 / 40 |
| Upstream credited | N/A | N/A |
| Independently confirmed | 15/40 (37.50%) | 17/40 (42.50%) |
| Exact typed schemas | 18/40 | 19/40 |
| Correctly named and typed fields | 260/328 (79.27%) | 263/328 (80.18%) |
| Missing / extra / mistyped fields | 36 / 0 / 32 | 36 / 0 / 29 |
| Mean / median task latency | 12.38 / 9.71 s | 12.25 / 10.02 s |
| Hosted requests / tokens | 20 / 36,795 | 21 / 52,138 |
| Estimated total / mean provider cost | $0.015189 / $0.000380 | $0.020323 / $0.000508 |

Both tasks in a batch incur its entire wall time, including quota waits. Charges use configured token prices and count each request once. This is an adapted public model reconstruction study with no official upstream evaluator. Dependencies were materialized for the agent. It does not measure full repository repair or Spider2 accuracy.

### Where the gain came from

Of the 15 profiling successes, 14 were retained. The interface policy fixed `int_account_monthly_usage`, `int_account_support_summary` and `stg_service_events`. It lost `dim_customer` by omitting four attributes. Both policies missed 22 tasks. Four discordant pairs provide limited evidence of general improvement.

Replaying local checks on the original profiling drafts kept 15 successes and 260 typed fields. The new drafts alone had 17 successes and 263 typed fields. Preflight made zero alias or type changes in the interface arm. One revision was requested and rejected. No additional strict matches came from either step. The comparison bundles the field evidence and prompt wording. It cannot separate their individual contributions. Keep revision optional and the default frozen.

### Project breakdown

| Pinned public project | Profiling strict | Interface strict | Interface typed fields |
| --- | ---: | ---: | ---: |
| [ravenstack_retention_analytics](https://github.com/Harshal131/ravenstack_retention_analytics/tree/34f694cc04ab45236a9b13d89374d03a0aec5cc5) | 2/9 | 4/9 | 80/98 |
| [Plant_Telemetry_Analytics](https://github.com/JimmyTRMT/Plant_Telemetry_Analytics/tree/8a39aef9118098a17fc6b3df589985a5fbed9a84) | 1/4 | 1/4 | 25/30 |
| [dbt_master](https://github.com/ghadfield32/dbt_master/tree/c68b21ff9d0e88ac5cfd91fa3a6c0e77dbb3b0e8) | 5/5 | 5/5 | 14/14 |
| [fin-crime-dbt-learning](https://github.com/phamhoangtuan/fin-crime-dbt-learning/tree/aa2dd09bb30b72aa3c105506c633d4a7dff61199) | 0/5 | 0/5 | 29/37 |
| [analytics-engineering-service-mart](https://github.com/quantameridian/analytics-engineering-service-mart/tree/47b100a8929fd709513a035db58230ba4941144c) | 5/9 | 6/9 | 68/79 |
| [analytics_engineering_lab](https://github.com/redefiningatta/analytics_engineering_lab/tree/b6f3ae044a1cf9664a734510e143e1f5fe111a4d) | 2/8 | 1/8 | 47/70 |

The six projects were screened for seed data and documentation quality before generation. The sample includes all eligible models from those projects. It favors documented tasks, and tasks within the same project share conventions. The observed range runs from no matches to all matches in a project. The two difficult remaining classes are incomplete public contracts and undocumented staging casts. An additional two models had the exact schema and incorrect rows. A local pass is insufficient evidence of business correctness.
