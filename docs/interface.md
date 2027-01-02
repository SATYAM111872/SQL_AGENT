# Reconstruct a model against a public interface

Use this opt-in path when the project has field descriptions, documented types or tests and the input relations are already available. It handles one target model at a time in DuckDB. The general repository agent still defaults to V1.

## Inspect the contract locally

Start with a trusted dbt project and a closed DuckDB file. Give the target's physical dependencies in the main schema using one `--input` per table.

```powershell
sql-agent-plan --interface --project ./shop --database ./inputs.duckdb --input raw_orders --input stores --model orders --objective "One row per order. Keep orders with no matching store."
```

The preview does not require an API key. It combines the objective, YAML definitions, supported dbt tests, consumer columns, aggregate profiles and potential joins. It labels exact projections separately from likely complete and partial documentation. Unique normalized names suggest field mappings. A unique value in today's data alone cannot establish a primary key. For a partially described fact with multiple roles for the same dimension, the agent looks for a single base table with a documented unique key before requiring its attributes.

Review the whole preview before authorizing generation. Model names, column descriptions, test literals and expressions, aggregate counts, JSON field names and README excerpts can reveal sensitive information. The model also receives its own prior SQL and compact diagnostics if revised. Only use appropriate project material. The profiler can scan each input multiple times and copies selected tables to private storage.

## Generate and inspect

```powershell
sql-agent-plan --interface --project ./shop --database ./inputs.duckdb --input raw_orders --input stores --model orders --objective "One row per order. Keep orders with no matching store." --generate --revise --output ./runs/shop-interface
```

The command requests one proposal and validates its SELECT locally with external access disabled. It can correct case differences and cast to supported declared scalar types when observed non-null values exist and all values round-trip. Matching the original representation on this snapshot cannot establish safety on future data. This policy has its own type handling and cannot be combined with `--money-types` or `--review-types`.

With `--revise`, a remaining issue can trigger one additional proposal, subject to the input budget and provider retries. A revision has to recover execution or strictly reduce the set of checks that failed. Checks cover required fields, unexpected fields under an exact projection, types, supported null, uniqueness, category and composite-key tests, and missing role attributes. General expression tests and relationship descriptions are planning evidence only. The selected SQL goes through isolated dbt execution. Original files stay unchanged.

Inspect `contract.json`, `selection.json`, `execution.json`, `checks.json` and `selected.json` in the new private run folder. A review result exits with status 1. A local pass still needs business validation. Compare actual outputs with independently specified expected rows including duplicates before trusting a model.

## Verify the study

The [protocol](interface_protocol.md), [input hashes](../configs/interface_tasks.json) and [policy lock](../configs/interface_release.json) define the prospective comparison. The [results](../reports/interface/results.md) include optional local replays. The following commands verify the published summaries and interactive report without API access or private databases.

```powershell
python scripts/score_interface.py --verify
python scripts/interface_effects.py --verify
python scripts/interface_report.py --check
```

To regenerate measurements, use a clean checkout, the pinned dependencies and the configured provider. This downloads the six pinned public archives and spends model quota. Do not regenerate the freeze. Inference pairs models from distinct projects for efficiency. Single-model CLI latency and token usage may differ. The evaluation builds each reference from the repository's own SQL only after both arms close. The adapter also uses target SQL during isolated preparation for eligibility, dependencies and input staging. Reference SQL and computed reference outputs stay out of the prompts and candidate selection. Repeated studies on these cases count as development work.

```powershell
python scripts/interface_tasks.py fetch
python scripts/interface_tasks.py prepare
python scripts/interface_trial.py infer
python scripts/score_interface.py
python scripts/interface_effects.py
python scripts/interface_report.py
```
