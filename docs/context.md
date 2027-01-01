# Profile a single dbt model

Use a trusted, closed DuckDB file. Name each physical input in `main` with a separate `--input`. The target cannot be an input. The source project needs a declaration for the target. Begin with a local preview.

```powershell
sql-agent-plan --profile --project ./shop --database ./inputs.duckdb --input raw_orders --model orders --objective "Preserve all orders and normalize status"
```

The preview needs no API key. It reports physical types, row counts, nulls, whitespace, compatible date formats, invalid time counts and selected distinct counts. The agent also checks repeated key names in candidate JSON objects. It looks for composite keys, relationships, published tests, missing downstream fields and multiple foreign keys to the same dimension. It removes unresolved `doc()` calls from description text in the synthetic dbt project, leaving original files untouched.

Before allowing a hosted request, inspect the entire preview. It can include sensitive project descriptions, identifiers, repeated JSON keys, accepted category literals and target-specific README prose. No sample rows are deliberately sent. The README filter skips fenced code, URLs and table rows but cannot guarantee confidentiality. Profiling can scan large inputs several times.

```powershell
sql-agent-plan --profile --project ./shop --database ./inputs.duckdb --input raw_orders --model orders --objective "Preserve all orders and normalize status" --generate --output ./runs/orders-profile
```

Add `--revise` to allow one additional proposal after an execution failure, missing required fields or surplus fields under an exact projection. A revision must execute and either restore execution or remove at least one field violation without introducing any. Hosted requests use the existing Gemini configuration and shared ledger. The CLI submits one model per request. The evaluation pairs independent public tasks from different repositories.

The output folder contains `contract.json`, `checks.json`, `selected.json`, staged data, traces and earlier attempts. Keep it private. The local cast step requires authored types and the same reversible full-row checks as the [planning trial](planning.md). The CLI checks selected outputs against supported column tests before reporting success. The benchmark independently grades every selected output even if a local check advises review. Aggregate evidence cannot resolve unspecified business logic.

## Reproduction

The [protocol](context_protocol.md) defines the targets, selection policy, latency calculation and documentation split. The [release](../configs/context_release.json) pins the policy, schedule and [manifest](../configs/context_tasks.json). The loader reuses the earlier SQL adapter for documented dbt models with CSV seeds. It screens projects before generation. It never executes repository hooks or downloaded Python. The grader separately renders the target query against the same staged inputs. These are single-model reconstruction tasks with direct dependencies already materialized.

Use `python scripts/score_context.py --verify` for a credential-free audit of the committed cohort, selections and summaries. It does not re-execute private databases. To repeat with the pinned environment, use a clean checkout with the provider configured. Inference consumes quota and can produce different responses. Reruns count as development work.

```powershell
python scripts/context_tasks.py fetch
python scripts/context_tasks.py prepare
python scripts/context_trial.py infer
python scripts/score_context.py
```
