# Output contracts and independent reconstruction

This document describes the original frozen study. Its source hashes are pinned to [commit 5c1ec25](https://github.com/SATYAM111872/SQL_AGENT/tree/5c1ec2558a214edd36f5eb93d82e0172871d42d7). Use that revision in a separate worktree for the original fresh evaluation. The current [source mapping study](../reports/lineage/results.md) reuses those tasks as development data.

The agent derives a contract from the task, dbt YAML, descriptions, tests and the model graph. It never receives target reference schemas, target SQL from the separate reconstruction source, or expected rows. In Spider2, the supplied starting project can contain an existing implementation to edit. The pipeline removes known target relations from the database inventory in the contract prompt.

## Policies

| Option | Change |
|---|---|
| V5 | Same generation and execution policy as frozen V1. The baseline run used V1 before the contract changes. |
| V6 | Select requested or missing documented outputs. Pass their exact declared projections, types where specified, relationships, unique keys, and task and field descriptions to generation. |
| V7 | Prioritize relevant SQL, model dependencies, downstream usage and shared identifier hints. |
| V8 | Check successful target materialization, names, specified types, declared non-null constraints and duplicate keys after dbt checks pass. |
| V9 | Permit at most one additional generation on contract violations, dbt test failures or classified SQL and dependency errors. Keep the first result on tied progress. |

Contract files stay in private run folders. Semantic guidance for grain, filters, aggregations and duplicates comes from matching phrases in accessible descriptions and the request. Relationships come from declared tests. Similar column names are hints. The selector prioritizes explicit model names, then missing models with column documentation, then the most relevant documented model. Incomplete declarations or multiple candidate targets can lead to an incorrect contract. Only specified constraints are enforced deterministically. Arbitrary join logic, filters and formulas require output-level checks.

V7 and V8 share the first V9 generation and database snapshot. V7 uses the state before contract checks and subtracts the measured validation duration. V8 keeps the validation result. These are paired observations with derived timing. They do not constitute independent provider runs. V9 uses the final selected snapshot. All stages use the same initial context for those three policies. Calls and costs in V7 and V8 are already included in V9.

## Metrics

Schema coverage counts expected column names with matching DuckDB types across every target table. A missing or unexecuted target contributes zero. Exact schema requires equality of the entire typed column set for all targets. For exact schemas, the offline comparator checks complete rows in both directions using EXCEPT ALL, preserving duplicates. Row and column order are ignored. Strict Spider2 success additionally requires positive upstream credit, a failing starting control, a successful changed target, passing local checks and a different output database. The external study has no Spider2 grade. Its strict criterion requires exactly the assigned file to change, successful target execution and checks, and complete typed output equality.

## Reproduction

From the repository root with the virtual environment active and original private runs and assets available, rebuild the development comparison offline.

```powershell
python scripts/contract_study.py c51c1c6d1b4e 3ab06cb05be4 714fc37e482b
python scripts/check_freeze.py
```

Use the following for new independent hosted development runs. Record the three printed IDs and supply them in that order to the study script with a fresh output directory. Avoid overwriting the archived study.

```powershell
sql-agent evaluate --split dev --variant v5
sql-agent evaluate --split dev --variant v6
sql-agent evaluate --split dev --variant v9
python scripts/contract_study.py V5_ID V6_ID V9_ID --out runs/new_study
```

The external cohort rule was saved in [fresh_cohort.json](../configs/fresh_cohort.json) before opening the project. After development, the release stage pins the selected policy, current configuration and code fingerprints. The included release file is retained for reproduction. The evaluation uses the [dbt Labs Jaffle Shop DuckDB project](https://github.com/dbt-labs/jaffle_shop_duckdb/tree/20cc904370818ceab08cf19f8fd196e9e81def88), with one missing-file task per SQL model. This is a custom reconstruction protocol over one public project. Its public availability means model pretraining overlap cannot be excluded.

On a fresh installation with an empty runs/fresh_study directory and the supplied freeze, use these commands. Inference uses hosted requests. The score stage runs only after predictions are complete.

```powershell
git clone https://github.com/dbt-labs/jaffle_shop_duckdb.git data/jaffle_pinned
git -C data/jaffle_pinned checkout --detach 20cc904370818ceab08cf19f8fd196e9e81def88
python -m venv runs/fresh_env
.\runs\fresh_env\Scripts\python.exe -m pip install -r configs/fresh_requirements.txt
$env:PYTHONPATH = 'src'
.\runs\fresh_env\Scripts\python.exe scripts/fresh_tasks.py prepare
.\runs\fresh_env\Scripts\python.exe scripts/fresh_tasks.py infer
.\runs\fresh_env\Scripts\python.exe scripts/fresh_tasks.py score
```

The project requires dbt 1.11 or newer. The initial environment with dbt 1.10.15 failed its version preflight before inference. The separate environment uses dbt-core 1.11.17, dbt-duckdb 1.11.1 and DuckDB 1.4.3 for both reference and candidate execution. The dependency list is saved in [fresh_requirements.txt](../configs/fresh_requirements.txt). The agent and scoring code remained frozen.

The trusted loader imports CSV seeds with DuckDB type inference and snapshots the input before building the full reference. The project runs in an isolated copy with external DuckDB access disabled. Each task receives only upstream model files selected from project lineage, documentation, tests, seeds and configuration. The target SQL and all downstream SQL are omitted. A reference build and inference use the same raw inputs. Scoring materializes views under their original database catalog name in separate disposable copies. No output comparison is sent to the model. All tasks from the same repository are correlated. A later rerun of this cohort is a reproduction, not new holdout evidence.
