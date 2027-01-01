# Public dbt model reconstruction and controlled repair

## External sources and task selection

We ran a single blind prediction per model from four public dbt projects. External authors supplied SQL, metadata and CSV fixtures. We defined the reconstruction task and ran the grader. This is a project benchmark with independent reference implementations. The source repositories do not publish an official score.

| Repository at pinned revision | Scheduled |
|---|---:|
| [Healthcare claims](https://github.com/jkimdatadev/healthcare-claims-dbt/tree/42d4d2a604ac819e9a953340873d7bb9f0d95022) | 11 |
| [SaaS analytics](https://github.com/danydegheady08-lang/saas-analytics-dbt/tree/0a58be6425cfd82b7a4c4480c5c2e0554d325a35) | 9 |
| [YouTube analytics](https://github.com/nikakarumidze/yt_analytics/tree/ae2493130cabafb922ab5ce9567e588ba22852c8) | 7 |
| [Revenue operations](https://github.com/kamilmoses/revops-analytics/tree/2d2ed5ec4aeb2d629ac6846f520ebbe330d2b9cb) | 3 |

The [frozen manifest](../../configs/public_models.json) pins all inputs, the existing V6 single-pass policy, model settings, each objective hash and the dependency list. We chose V6 based on the prior repository reconstruction study. V1 remains the CLI default. The explicit-contract V9 study addresses a different question.

We screened repository inventories and template compatibility before freezing. Five projects entered the reference builder. The [BNPL project](https://github.com/FATIMA-FARMAN/fintech-bnpl-analytics/tree/155409dac269a9e962e7771d5f8b8033ee3d4e96) contributed no eligible models. Included models needed public column or model documentation, resolved inputs, a supported deterministic query and a nonempty output. Of 71 models screened, 34 qualified. We prioritized staging models, then sorted by name and repository and froze the first 30. This favors staging work (20/30). Four additional eligible models were set aside. No substitution was allowed after inference started. All screened projects should now be treated as development data.

The generator received a single target's authored descriptions, documented column names, project variables, direct upstream relation names and input schemas. We materialized upstream relations in DuckDB, so each model could query physical tables directly. No target SQL, expected rows, target schema inferred from execution, answer files or original project hooks were supplied. Some tasks depend on other models in the same project. The cases are correlated. The benchmark measures reconstruction given dependencies, not an end-to-end repository build.

## Reference execution

The builder interprets a limited subset of dbt syntax without executing third-party Jinja. It translates literal references, settings and selected built-in macros, and uses full refresh for incremental logic. CSV types are inferred with explicit seed overrides where supported. YouTube date strings are preserved for the upstream date parsers. We inspected compatibility errors during preparation. This is an adapted DuckDB benchmark, not a sealed third-party exam.

For grading we execute each reference again against the staged inputs. The installed dbt adapter expands `dbt.type_numeric()` to `numeric(28,6)`. The preparation adapter used `decimal(18,3)` for two targets. Neither is an upstream input to another selected task. Both strict scores are recorded so the impact is visible. We verify that all other recomputed references match the preparation build before writing scores.

Strict credit requires changing the requested file, successful execution of the target node, the full set of named columns and types, and equal row multisets in both directions using DuckDB `EXCEPT ALL`. Column and row order are ignored. Extra columns fail the schema check. Coverage counts exact name/type pairs divided by all reference columns, including failed tasks. No data tests were imported. Latency includes quota waits and dbt processing. Token costs use the configured rates and exclude local compute. The offline test suite overlapped part of the run.

## Repair diagnostics

These use the previous custom analytics tasks. They do not increase the public sample. The probe uses a read-only DuckDB `DESCRIBE` and a literal materialization check for simple physical-table SQL. It passes the issues to one Gemini repair with the V8 context and runs the normal isolated dbt checks on the returned model. Preflight avoids a first full dbt invocation. Only the probe uses this policy.

1. Replay all ten previously injected SQL faults. Grade both the broken query and the repair against the independent SQLite oracle.
2. For all 30 correct proposals, change only table materialization to view. Check the original SELECT against SQLite, require an actual SQL file edit and verify a physical table after repair. Report how many query bodies changed. This measures a narrow materialization repair risk. It cannot establish a 5% upper bound on general repair regressions.

The probes start from cached SQL. Timings include preflight, feedback, generation and final dbt validation. Neither timing includes the original request to generate the cached model. Performance differences reflect both method and rate-limit timing.

## Reproduction

Use the README setup with Python 3.12. A clean checkout can verify published totals offline. The remaining commands need network access for public sources and the configured Gemini key for inference. Use a fresh run directory. The lock prevents changing the agent configuration during reproduction.

```powershell
python scripts/verify_public.py
python scripts/fetch_public.py
python scripts/public_models.py prepare
python scripts/public_models.py infer
python scripts/score_public.py
```

To repeat the separate diagnostics, first [generate the original local analytics proposals and fault trials](../analytics/method.md). Then run the following commands. Hosted outputs and timings may vary.

```powershell
python scripts/repair_probe.py
python scripts/score_probe.py
```

The reports contain counts, model names, changed paths and execution evidence. The references, downloaded datasets, credentials and private run artifacts remain outside Git.


## Follow-up on actual execution failures

After the public first pass closes, replay every failed dbt run with the original proposed SQL. V9 receives one opportunity to repair supported local errors. The follow-up asks it to handle mixed text conversion formats. This is a development intervention informed by observed failures. It cannot change the first-pass result. The grader verifies that each starting proposal matches its frozen predecessor. Timings reflect replay and repair and exclude the initial proposal request.

```powershell
python scripts/public_retry.py
python scripts/score_public.py --retry
```
