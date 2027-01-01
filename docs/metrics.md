# Measurement guide

The report command reads saved JSONL traces, checkpoint state and separate score files. Statistics are descriptive. Nulls and blank CSV values denote unavailable observations.

| Metric | Definition |
| --- | --- |
| scheduled, attempted, completed | Requested IDs, IDs other than pending or unavailable, and terminal passed, failed or crash records. Completion divides terminal records by scheduled IDs. A crash can be a workspace policy refusal. |
| scored, correct, incorrect, accuracy | Grader returns, ones, zeros and ones divided by grader returns. The held-out report also gives successes divided by attempted tasks as a conservative coverage measure. |
| check_pass, first_pass | Fraction of attempts ending with all enabled local checks passed, and fraction passing at round zero. Missing or skipped tests cannot establish correctness. |
| first_compile, compile, execution, tests | Fraction of observed first dbt compiles, selected compiles, selected runs and selected test commands returning zero, respectively. Empty test selections do not count. A successful compile does not guarantee that DuckDB will bind columns. |
| invalid_patch, tool_error_rate | Rejected patch calls divided by patch calls, and error spans divided by tool spans. Unsafe rejections count attempted tasks with an unsafe patch error. |
| error rates | Fraction of attempts with the named category at least once. Timeout and budget rates use the terminal reason. Errors may overlap. |
| repair_recovery | Tasks eventually passing local checks after a repair divided by tasks starting repairs. Interventions count semantic warnings that blocked acceptance. Verification recovery uses attempts with any intervention as its denominator. |
| early_stop, repeated | Fraction of attempts passing on round zero or halted for repetition, and fraction halted for repetition. |
| lines, modified, steps | Insertions plus deletions across accepted patches, distinct paths touched, and recorded events respectively. Tools cover timed inspection, staging, patching, execution and verification events. |
| latency | Active solver wall seconds including quota waits, excluding separate scoring and data acquisition. P90 and P95 use inclusive linear interpolation. Per-task tool time includes dbt. Retry time counts backoff sleeps. |
| requests, tokens | Every outbound attempt including retries. Input tokens use provider prompt counts. Output equals total less prompt, including reasoning. Context estimates use serialized characters divided by four. |
| estimated_usd | Successful calls at standard list prices. Unknown failed-call costs are excluded. Cost per correct divides all tracked cost by credited tasks. The ledger conservatively reserves a maximum for attempts with unknown usage. |
| rate limits, retry success, cache hits | HTTP 429 count, successful retry requests divided by all retry requests, and response-cache hits divided by hits plus outbound calls. |
| resume completion | Resumed task records reaching terminal status divided by records with multiple task_started events. A newly downloaded input has no earlier inference attempt. |
| paired results | Common scored IDs for grader changes, common attempted IDs for changes to local checks. Exact two-sided binomial test on discordant pairs under equal probability of a gain and loss. No multiplicity correction. |
| uncertainty | Wilson 95% interval on credited/scored counts. Shared repositories and selection effects may violate independence. Three development examples cannot establish superiority. |

Mean fields use attempted tasks. Repository breakdown uses task prefixes. All official instruction rows use the same DBT category. Finer category labels, exhaustive retrieval relevance annotations, actual billing and true provider quota balances are unavailable. No custom pass rate substitutes for a benchmark grade.

## Data retention

Each run directory contains run.json, per-task trace.jsonl, checkpoint.json, numbered candidate files, prediction.json, prediction.duckdb, a work directory and, when available, submission and score files. The trace stores categories and timing. Private checkpoints and dbt artifacts may include SQL, identifiers, diagnostic excerpts and database contents. The SQLite ledger contains model responses for replay. Keep all of runs/ private, including on synced drives. The compared task rows, aggregate reports and curated example trace are safe to inspect separately.

## Coverage and attribution

Scored coverage divides evaluator returns by scheduled tasks. Credited per attempt divides positive evaluator returns by all attempts, including policy refusals. It is a descriptive lower bound. First static patch pass counts first patch applications that cleared validation, including path and reference validation, over observed first applications. Daily budget fraction is run requests divided by one configured daily limit. Multi-day runs can exceed one.

For every prediction with both databases present, `identical_input` compares bytes. The selected candidate's `changed_files` is the final net SQL diff ignoring surrounding whitespace. The agent reconstructs older diffs from saved candidate SQL and original sources. `executed_changes` lists changed model files with a successful model node in the selected dbt run. An empty list indicates no recorded matching success. Compile, execution and tests are separate outcomes. A skipped step or empty successful test selection has a null outcome.

`score` is the upstream grade. `original_score` is the starting database grade, reused for byte-identical files or recorded separately in control.json. The score command with `--controls` measures starting databases for credits after inference. Add `--only-missing` to retain existing grades. `credited_with_checks` counts credited tasks with successful local workflows.

The legacy field `confirmed_completion` measures execution attribution. It requires at least one successful changed model, a different database, successful compile and run, all enabled checks passing, an upstream grade of one and an original grade of zero. A missing grade or missing baseline for an otherwise eligible positive leaves confirmation pending. This conservative measure cannot establish that every edit was necessary or prove semantic correctness. Confirmed per attempt includes staging refusals in the denominator. Terminal status and benchmark grade stay separate.

Repair comparisons use the round-zero database saved before feedback and the selected final database. The first snapshot's time ends before snapshot persistence. Final time includes persistence, any repairs and selection. A byte-identical pair shares a grade. Execution comparisons omit pairs where either side never ran. All upstream grades are kept separate from changes in local execution.

## Independent output comparison

The offline `scripts/independent_check.py` checks positive grades after inference. For every evaluator target table it compares all names, DuckDB data types and complete rows using EXCEPT ALL in both directions. Column order and row order may differ. Missing relations fail the check. Duplicate rows count. A supplemental projection permits extra fields while retaining every reference column, type and value. The stricter measure remains primary.

Independent confirmation requires execution attribution, a complete exact match and a starting database that fails the same comparison. The implementation is separate from the upstream grader but shares its reference databases and table list. It cannot test unobserved inputs or establish correctness of the reference itself. The dashboard shows a blank independent total until all credited predictions have comparisons. The script records comparisons separately under each run and never sends results back to inference.

Historical `test` IDs were examined during debugging. Treat all 68 scheduled IDs as development data in subsequent analyses. A future unbiased evaluation requires new repositories or tasks with no prior inspection or overlap.
