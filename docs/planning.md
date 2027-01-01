# Plan one model before generating SQL

Use `sql-agent-plan` for a single documented model that reads already materialized tables in DuckDB. A separate command keeps the default agent unchanged. Install the project in editable mode as shown in the [README](../README.md). If the command is unavailable, use `python -m sql_engineering_agent.planning`.

## Preview locally

```powershell
sql-agent-plan --project ./shop --model orders --objective "Build orders at one row per order"
```

Given an `orders` declaration with a unique, non-null `id`, a consumer that reads `orders.total`, and a singular test that rejects negative `orders.fee`, the preview shows the two additional fields and the tests on `id`. The static parser infers field names from singular tests. It does not translate their predicates into business rules.

* The project must have a single dbt root and a target declaration under `models/`. The scanner skips the target SQL, generated directories and evaluation files. It attributes columns to direct references, qualified joins, simple pass-through CTEs and unambiguous single-source expressions. Ambiguous joins and unsupported Jinja can hide dependencies.
* Column rules include unconditional `unique`, `not_null` and bounded literal `accepted_values`. Configured or filtered rules are skipped. Enforced contracts and explicit projection limits keep conflicting consumer fields separate. Review the preview if a task mentions dropping or anonymizing data.
* Only types explicitly published for this model are candidates for automatic casts. The command supports common scalar DuckDB types. It skips missing, unsupported, all-null and lossy fields. It checks every value in both directions on the supplied snapshot. A rebuild must produce the intended types and preserve the original row multiset when cast back. A narrow integer can still overflow on future data.

## Generate with selected inputs

```powershell
sql-agent-plan --project ./shop --model orders --objective "One row per order with total and fee" --generate --database ./inputs.duckdb --input raw_orders --input raw_fees --output ./runs/orders-plan
```

Use a trusted, closed DuckDB database. Repeat `--input` for each physical table in `main`. The command rejects views, duplicate inputs and the target itself. It copies only the selected tables into a new database and writes a minimal dbt project outside the original source tree. Keep the output directory private. It contains inputs, predictions, SQL and execution logs.

Generation uses the configured Gemini provider and shared budget. The prompt includes the objective, published names, descriptions, applicable tests including category literals, input metadata and derived format hints. Review that information before allowing a hosted request. The command permits one proposal, with provider retries and no model-based repairs. The cast step uses local dbt execution.

Inspect `proposal/requirements.json`, `checks.json`, `typed/decision.json` and `selected.json`. An exit code of 1 calls for review. An interrupted provider request can leave a partial run. The final CLI checks reconcile the downstream projection with the original dbt declaration. These diagnostics do not choose between generated proposals. Passing them cannot establish that the joins, grain or values match the intended output.

## How the prospective cohort was built

The [protocol](planning_protocol.md) and [release hashes](../configs/planning_release.json) pin the two generation policies, type check, prior releases, public grading code and prospective manifests. The [source inventory](../configs/prospective_tasks.json) contains the case list, file hashes, dependencies, objective hashes and exclusion reasons. These are adapted public model reconstruction tasks. Repository screening looked for seeded DuckDB projects with readable declarations and included a project with explicit types. This is a convenience sample.

| Pinned repository | Eligible | Excluded |
| --- | ---: | ---: |
| [wonderfulstory/duckdb_project_toy](https://github.com/wonderfulstory/duckdb_project_toy/tree/8cbbcd2e7dd3863a6e4130fde892d391bf118fc4) | 0 | 5 |
| [juansvelasquez67-eng/saas-revenue-dbt](https://github.com/juansvelasquez67-eng/saas-revenue-dbt/tree/735674c055cba9a21f59804d5288131a40f5fc39) | 9 | 0 |
| [jackptoke/ifq719-assignment2-dbt-streamlit](https://github.com/jackptoke/ifq719-assignment2-dbt-streamlit/tree/6fe8638f04a52c8eba80883802243eb7510516e6) | 1 | 6 |
| [hjoaquim/dbt-airlines-pipeline](https://github.com/hjoaquim/dbt-airlines-pipeline/tree/135ec2755b1e2cbc9e8396371864b287c8e33b5b) | 6 | 0 |
| [meiradania/ai-readiness-observatory](https://github.com/meiradania/ai-readiness-observatory/tree/bbd088e7225c6bb0abbd7d05600d8ff03ac5eaa0) | 4 | 3 |
| [thibeaults96/stellar-pipeline-dbt](https://github.com/thibeaults96/stellar-pipeline-dbt/tree/1d528de8b722095d5a53fe2652872cff43fb330f) | 0 | 3 |
| [sidekick0361/invoice-ledger](https://github.com/sidekick0361/invoice-ledger/tree/7c61d669b6236b5040e4c950777536f6d8b737c9) | 5 | 0 |
| [ethanstuart/takeHomeAssessment-dataEngineer](https://github.com/ethanstuart/takeHomeAssessment-dataEngineer/tree/96b6abef5ff9596b99d8f0808d47b7a2c91b044b) | 4 | 0 |
| [R-Geri/brewcraft-analytics-warehouse](https://github.com/R-Geri/brewcraft-analytics-warehouse/tree/fb13ab06c915f44513ba3133568c007df9bd8770) | 6 | 0 |

Of 52 candidate models in this pool, seven lacked documentation, six used unsupported SQL or templates and four had unresolved inputs. All 35 remaining tasks were included. Eligibility is computed before inference. The loader checks for byte-identical earlier fixtures and target files, which cannot detect every derivative. Public repositories may be present in provider training data.

The preparation step renders a restricted subset of reference SQL in DuckDB to build upstream tables and screen empty outputs. It never executes downloaded hooks or repository Python. The solver receives only each task's direct inputs, a synthetic project with public names and descriptions, and its objective. The planned arm also extracts public field names and test constraints from project files. The type pass reads author-provided YAML types. There is no grading feedback during generation. A model used elsewhere as a consumer can itself be a task. This tests isolated reconstruction given completed neighbors, and cannot establish full-project success.

The independent grader re-renders the target from the pinned repository against the same input snapshot. It compares exact DuckDB types and names without requiring column order, then checks both directions with `EXCEPT ALL` after aligning by name. SQL adaptation, inferred seed types and a single snapshot limit what even a strict match proves. An execution failure contributes zero covered fields and remains in the denominator. No official upstream score applies.

## Reproduce and audit

The following checks use the committed reports and source hashes. They recompute summaries and pairings without credentials or downloaded data. They do not re-execute SQL.

```powershell
python scripts/score_planning.py --verify
python scripts/diagnose_planning.py --verify
python scripts/planning_report.py --check
```

To repeat the prospective trial in a clean checkout with the pinned environment and the documented provider settings, use the commands below. The first fetches public archives. Inference requests 70 proposals plus any transport retries. The runs directory must start without `prospective/`. Reuse the committed freezes. A repeated run is development work and may produce different outputs. Scoring writes the corresponding local reports.

```powershell
python scripts/prepare_prospective.py fetch
python scripts/prepare_prospective.py prepare
python scripts/planning_trial.py infer
python scripts/planning_trial.py types holdout
python scripts/score_planning.py holdout
python scripts/diagnose_planning.py holdout
python scripts/planning_report.py
```

Development replay requires the earlier [reconstruction](../reports/grounded/results.md) and [review](../reports/review/results.md) workspaces. With those available, run `python scripts/planning_study.py infer`, then the types, scoring and diagnostic commands with `dev` in place of `holdout`. The optional `python scripts/check_narrowing.py dev` simulates a blanket type rule on disposable output copies. It cannot run on the prospective cohort. Private checkpoints and downloaded sources are excluded from Git.
