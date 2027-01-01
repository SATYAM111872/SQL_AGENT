# Development evaluation and release decision

**Keep V1 as the default.** On the same eight available tasks, V2 fixed one local failure and doubled mean latency. Neither policy produced an additional exact reference match. No automatic repair trigger qualified. V2 remains available for explicit experiments.

## Counts and interpretation

| Cohort | Scheduled | Attempted | Graded | Upstream credits | Local checks passed | Attributed | Independently confirmed |
|---|---:|---:|---:|---:|---:|---:|---:|
| V1 development, 2a04056bebd4 | 9 | 8 | 8 | 2 | 2 | 1 | 0 |
| V2 development, 02b2bef39265 | 9 | 8 | 8 | 2 | 3 | 2 | 0 |
| Historical V1, 0aedbbe2b4cd | 59 | 56 | 52 | 8 | 9 | 3 | 3 |

The development policy runs used separate Gemini generations, the same ordered IDs, budget, temperature zero and mirrored assets. biketheft001 was unavailable. All positive grades had starting-database controls. Both new runs earned 2/8 (25%) credits and 0/8 strict confirmations. The two policies share tasks, so the rows cannot be pooled as independent observations.

The upstream grader measures selected database content. Attribution requires a changed model that ran successfully, successful local checks, changed database bytes, a positive grade and a zero starting grade. The separate offline comparison also requires exact column names and types, complete joint rows and duplicate counts for each target table, and a failing starting comparison. It compares all target columns even when the upstream grader ignores some. It shares the upstream references and cannot prove semantic correctness on other inputs. A missing strict match can reflect an overly restrictive schema requirement.

- Both maturity001 predictions matched every expected field, type and row when projected onto the reference columns. Each output table had an additional column. Allowing extra columns gives one matching credited task per policy.
- Both lever001 predictions had 17 columns against 27 expected, omitting 11 and adding one. V2 passed local checks and still had an incomplete output. The V1 run failed locally after partial execution.
- salesforce001 passed local checks and earned zero in both runs.
- The historical 8/52 includes five unchanged credits. Three attributed outputs passed the independent comparison, or 3/56 attempts. These cases have since been inspected and now belong to development. The original test split name is retained solely for provenance.

See [paired cases and controls](dev_v3/independent.json), [historical controls](historical_dev/independent.json) and [task evidence](dev_v3/task_results.jsonl).

## Repair effect and cost

| Metric | V1 | V2 |
|---|---:|---:|
| Requests including retries | 8 | 22 |
| Reported tokens | 64,689 | 177,490 |
| Estimated USD | 0.024970 | 0.067240 |
| Mean solver seconds per attempt | 15.57 | 33.73 |

V2 entered repair on six tasks, with 13 repair rounds and one HTTP 503 retry. Total usage for the new comparison was 30 requests, 242,179 reported tokens and USD 0.092210 estimated. Failed-call usage is unknown. Solver time includes local work and throttling. Other local processes were active during measurement.

The [within-V2 comparison](dev_v3/repair/repair_pairs.json) holds each first generation constant. Execution recovered on analytics_engineering001 and lever001 among six pairs where both sides reached execution. Only lever001 gained all local checks. Across eight pairs there were zero grade gains, zero grade regressions, zero independent fixes and zero independent regressions. The separate V1 versus V2 comparison also had zero changes on the two output measures. Eight observations provide little information about general repair effectiveness.

## Replay of archived failures

The [36-proposal replay](replay_v3.json) uses saved historical proposals in isolated copies. It performs static checks and dbt compile without model generation, materialization or regrading. These results measure compatibility only.

| Historical failure | Cases | Static pass | dbt compile pass |
|---|---:|---:|---:|
| Dependency | 15 | 7 | 6 |
| SQL or Jinja | 14 | 10 | 7 |
| Compilation | 7 | 7 | 7 |
| Total | 36 | 24 | 20 |

The earlier replay compiled 10 of the 29 dependency and validation cases. This replay compiled 13. Package-scoped raw references fixed both recharge cases and a missing length test was implemented for hive001. The generator now sees exact local paths, source names and package-qualified syntax. Unknown references remain errors. Similar names are repair suggestions only.

Valid transformations previously blocked included explicit relation unions, grouping, project variables, flag branches and surrogate keys. Static validation now also accepts a same-name alias and main schema. The three SQL cases clearing static checks but failing compile were airbnb001 with duplicate model declarations, airbnb002 with missing src_hosts and atp_tour001 with missing to_date_key. These are separate from the seven original compilation failures.

Four templates remain blocked. activity001 requires an unsupported package DSL. airport001 interpolates database-derived pivot values through a macro. jira001 uses an unconfigured epic variable. quickbooks001 supplies target_schema to an installed macro expecting schema. The remaining dependency cases include absent declarations, incorrect package or source names, and the missing stg_zuora__subscription model. No missing output was replaced by an existing answer table.

The seven original compilation failures now compile through staged package documentation, removal of a duplicate warehouse mapping and a limited set of DuckDB macro and test implementations. The integration suite deliberately violates four fallback tests and verifies they all fail.

## Freeze and limitations

The [release snapshot](../configs/frozen_v3.json) pins V1, configuration, prompt, source hashes, dependency lock and excluded IDs. The paired live runs used dependency-index-v3. The v3.1 release additionally handles package-scoped input bindings and missing generic tests. The [staging check](dev_v3/staging_equivalence.json) found identical generated inputs and macro files for all eight available development projects. The later compatibility changes were tested by replay and offline tests. No fresh end-to-end accuracy claim is made for those changes.

All 68 original IDs are reserved for development, including unavailable examples. No untouched run was performed. A new holdout requires previously unseen projects with independent inputs and references. See the [reproduction commands](../README.md#reproduce-the-latest-development-study).
