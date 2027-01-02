# SQL Engineering Agent

A Python agent for generating and repairing dbt models in DuckDB. It inspects repository metadata, proposes SQL edits, checks dependencies and Jinja, runs dbt on an isolated copy and records the evidence for each candidate.

[Field planning](docs/interface.md) | [Paired evaluation](reports/interface/results.md) | [Input profiling](docs/context.md) | [Independent results](reports/context/results.md) | [Type policy](reports/context/width.md) | [Decimal precision](reports/context/currency.md) | [Planning explorer](reports/planning/explorer.html)

## Evaluation

**Latest independent evaluation** · The agent compiled and ran all 25 newly sourced models. It matched 7/25 exactly (28%) and recovered 180/285 typed fields (63.16%). Compared with the same proposals before the local rules, it fixed two models and lost none. Mean latency was 11.58 seconds and estimated model cost was $0.000497 per task.

**Development result** · The same rules reached 28/40 strict (70%) and 304/328 typed fields (92.68%) on the earlier cases used for error analysis. Both accuracy targets were met there. They remain open on unseen projects. [Study and limitations](reports/interface/shape.md) · [Download the interactive comparison](reports/interface/explorer.html)

The agent is reliable at producing runnable SQL. Exact business logic and complete typed outputs remain open problems. A strict match requires a changed model, successful execution, exact column names and DuckDB types, and every row with the correct multiplicity.

| Separate prospective studies | Compiled / ran | Strict matches | Correct fields | Mean latency |
| --- | ---: | ---: | ---: | ---: |
| [Planning and declared casts](reports/planning/results.md) | 34 / 33 | 14/35 (40.00%) | 211/282 (74.82%) | 12.58 s |
| [Profiling, revision and declared casts](reports/context/results.md) | 47 / 47 | 11/47 (23.40%) | 297/380 (78.16%) | 12.99 s |
| [Conservative type replication](reports/context/width.md) | 16 / 16 | 3/16 (18.75%) | 91/109 (83.49%) | 11.42 s |
| [Field planning and preflight](reports/interface/results.md) | 40 / 40 | 17/40 (42.50%) | 263/328 (80.18%) | 12.25 s |
| [Field expansion and staging types](reports/interface/shape.md) | 25 / 25 | 7/25 (28.00%) | 180/285 (63.16%) | 11.58 s |

In the earlier 40-model trial, the profiling baseline matched 15. The field planning policy fixed three and lost one. The local checks and optional revision added no strict matches. Open the [paired explorer](reports/interface/explorer.html) locally to compare each stage.

Every scheduled task was attempted and independently graded. There is no official upstream score for these adapted public projects. The cohorts differ, so the table cannot isolate the effect of changing prompts. All five are now development data. The prospective targets are 60% strict and 90% typed coverage.

**What the replays changed.** Declared casts lost four previously correct results in the profiling study. A conservative policy recovered those and five more on that development set, reaching 20/47. It regressed one task in the earlier planning set. A later [staging-only monetary policy](reports/context/currency.md) recovered four more matches in one project, moving the 16-task development replay to 7/16 with 95/109 typed fields. It has no fresh evaluation yet. The CLI default remains V1.

Download the [earlier interactive explorer](reports/planning/explorer.html) and open it locally to compare the same models across planning policies, including regressions.

## Try it on your own dbt project

After setup, inspect the fields required by downstream consumers, dbt column tests and explicit types. The first command is local. The second sends a single generation request with provider retries. Replace these example paths with your own.

```powershell
sql-agent-plan --project ./shop --model orders --objective "One row per order with total and fee"
sql-agent-plan --project ./shop --model orders --objective "One row per order with total and fee" --generate --database ./inputs.duckdb --input raw_orders --input raw_fees --output ./runs/orders-plan
```

The command accepts one documented model and selected physical DuckDB tables. It keeps the source project unchanged. A reversible cast requires a published type, checks on every generated value and a successful local rebuild that preserves the rows. Inspect `checks.json` and `selected.json` in the new output directory. Keep this directory private. Read the [usage and evaluation guide](docs/planning.md) before using hosted inference.

To preview field mappings, join candidates and key constraints, add `--interface` to a command with `--database` and `--input`. With `--generate`, the agent also runs local preflight checks before dbt. Add `--revise` to permit one additional proposal when issues remain. The optional `--expand-fields` and `--staging-types` flags enable the two local rules evaluated above. Review the [interface guide](docs/interface.md) for privacy, type checks and limits.

Add `--profile` for a local input profile. With `--profile --generate`, the optional `--revise`, `--review-types` and `--money-types` flags enable targeted revision, conservative type review and staging decimal inference respectively. See the [profiling guide](docs/context.md) and [currency example](reports/context/currency.md) for their limits.

For a full dbt project, `sql-agent contract --grounded` previews source mappings and `sql-agent local --variant grounded` allows one targeted model repair. The general CLI default remains V1.

### Review an existing prediction

For one top-level SQL file backed by physical DuckDB inputs, inspect the generated model against the real project's downstream field references, declared types and supported tests. Use the folder containing `contract.json`, `prediction.json` and `prediction.duckdb` from the original run. Pick a new output directory.

```powershell
sql-agent-review --project ./shop --model stg_orders --prediction ./runs/RUN_ID/local --output ./runs/orders-check
```

The default is local and read-only with respect to your project. Inspect `review.json` for issues and their source files. To permit one hosted revision, use a different output directory and add `--repair --database ./inputs.duckdb`. Only use a trusted original input database. The request includes the prior SQL, task, input metadata and extracted requirements. `selected.json` holds the chosen SQL. A successful local review can still miss business logic errors.

<details>
<summary>Previous experiments and baselines</summary>

- [Downstream reviewer](reports/review/results.md) and the [earlier interactive comparison](reports/grounded/explorer.html)
- [Original public V6 run](reports/public_models/results.md) and [adaptation details](reports/public_models/method.md)
- [30 explicit custom analytics contracts](reports/analytics/results.md) and [SQLite oracle method](reports/analytics/method.md)
- [Source mapping](reports/lineage/results.md) and [model comparison](reports/lineage/comparison.html)
- [Schema-aware V5 through V9 study](reports/contracts/results.md) and [policies](docs/contracts.md)
- [Paired V1 and V2 development study](reports/development.md)

For historical reproduction use the documented release or commit `014a935` for the previous public study. All previously inspected Spider2 tasks count as development data.

</details>

## Quick start

From the project root on Windows with 64-bit Python 3.12 and Git installed, use PowerShell.

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\sql-agent.exe demo
.\.venv\Scripts\sql-agent.exe dashboard
```

If the system shell selects Anaconda 3.11, create the environment with the 3.12 executable instead. On this machine it is at `$env:LOCALAPPDATA\Programs\Python\Python312\python.exe`.

Open [the local dashboard](http://127.0.0.1:8000). Stop it with Ctrl+C. For the remaining examples, activate the environment or replace `sql-agent` with the executable path above. On Linux, create a Python 3.12 venv, run `source .venv/bin/activate` and use the same pip arguments.

The demo intentionally references an absent amount column. A scripted response fixes the query, then dbt recompiles, materializes the model and checks uniqueness, non-null columns and a singular test. No hosted requests, data downloads or keys are required. The integration test asserts customer totals of 22 and 3 and confirms the input database remains unchanged.

The Dockerfile builds an optional CPU-only runner. From the root use `docker build -t sql-agent .` followed by `docker run --rm --network none sql-agent demo`. The build context excludes credentials, databases and runs. Docker was unavailable on the development host.

## Workflow

```mermaid
flowchart TD
  A[Task and dbt project] --> B[Isolated project and DuckDB copy]
  B --> C[Discover models, declarations, dependencies and schema]
  C --> D{Routing policy}
  D -->|Complex V4| E[Structured plan]
  D -->|Direct| F[Generate SQL edits]
  E --> F
  F --> G[Check paths, refs and SQL]
  G --> H[dbt compile, run and test]
  H --> I{Checks pass?}
  I -->|Optional| J[Check declared shape, grain and transformations]
  G -->|Rejected| K[Diagnose failure]
  I -->|No| K
  J -->|Concern| K
  K -->|Budget left and progress| F
  K -->|Stop| L[Save best reached stage]
  I -->|Yes| L
  J -->|Clear| L
  L --> M[Separate upstream grading process]
  L --> N[Trace, report and dashboard]
  M --> N
```

- **Repository tools** read YAML, literal ref/source edges, tests, macros and materialization settings. A generated manifest supersedes parsed edges when available. Missing declared models receive priority. SQL excerpts are ranked by task terms and trimmed to fit.
- **Database tools** read metadata, estimated row counts and constraints. Shared ID columns are possible relationships. Programmatic sample reads are opt-in and capped. Inference receives no samples.
- **Generation** uses Pydantic schemas, Gemini structured outputs and a narrow SQL/Jinja allowlist. SQLGlot parses DuckDB queries. Only SQL under models/ can be changed.
- **Execution** uses an isolated Python child running dbt-core with an argument list. Selected models include ancestors. The adapter has external file access disabled. Parse and build are also available through the Python wrapper.
- **Repair** records each candidate and applies replacements only after validation. It stops on repeated errors, time limits, policy refusals, budget exhaustion or success. The deepest stage wins and the earliest candidate wins ties. Feedback comes from execution and local checks only.
- **Measurement** uses SQLite request accounting, per-task JSONL events, atomic checkpoint files, selected database snapshots and separate evaluator output. The API and CLI call the same solver.

## Configuration and cost controls

Keep the existing .env private. For a new installation, copy [.env.example](.env.example) to .env and supply GEMINI_API_KEY. A comma-separated list or numbered LLM_API_KEY_1 through LLM_API_KEY_3 is supported. KEY_INDEX selects one key for the entire process. No automatic failover is performed.

[Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) apply per project, with daily resets at midnight Pacific. The actual remaining quota is visible to the project owner in [AI Studio](https://aistudio.google.com/rate-limit). The local ledger knows only this installation's traffic. Use one shared QUOTA_PROJECT unless ownership of independent projects is verified. Set the project name and its authorized daily, minute and cost limits explicitly for each independent launch.

The defaults are 400 attempts and USD 3 per Pacific day, five requests and 200,000 input tokens per rolling minute, 12 attempts per task, two HTTP retries, three repair rounds, a 600-second task deadline and a 120-second dbt batch timeout. Each runner issues one model request at a time. Use one runner per run ID. The ledger reserves a request and an upper price estimate before sending. It uses request bytes as a conservative token proxy for admission. Successful calls reconcile to token metadata. Failed attempts retain their reservations. Timeouts, 429s and transient errors use bounded exponential backoff with jitter and Retry-After support.

The default is gemini-3.1-flash-lite at temperature zero. The [standard text rates](https://ai.google.dev/gemini-api/docs/pricing) checked on 2026-12-31 were USD 0.25 per million input tokens and USD 1.50 per million output tokens including thinking. Estimates ignore free-tier credits. Set INPUT_PRICE and OUTPUT_PRICE explicitly when changing LLM_MODEL. Model aliases can change upstream.

```powershell
sql-agent budget --tasks 68 --variants 5 --calls 2
```

This hypothetical matrix needs 680 calls before retries and up to 2,040 with two retries. At maximum configured input and output, its conservative price ceiling is USD 43.43. The experiment here uses a small development matrix and a single frozen held-out policy.

## Use a local project

```powershell
sql-agent local --project .\shop --database .\shop\shop.duckdb --objective "Add monthly revenue by customer" --variant v2
```

Use a reviewed project with conventional models/, macros/, tests/ and locally installed packages. The runner replaces the profile with a local DuckDB profile and uses schema main. Code snippets, schema metadata and sanitized diagnostics go to Gemini. Only use data approved for that service. Review `runs/RUN_ID/local/prediction.json` and the work directory before applying SQL to the original repository. No user source files are overwritten.

## Spider2-DBT

[Benchmark notes](docs/benchmark.md) cover licensing, exact input and evaluation paths, version selection and isolation. The pinned revision has 68 instruction records. The seeded split groups related projects into 9 development and 59 held-out tasks. Review [the exact IDs](configs/splits.json) before experiments.

```powershell
sql-agent setup --source repo
sql-agent setup --source drive --split all
sql-agent inspect --task analytics_engineering001
sql-agent run --task analytics_engineering001 --variant v2
```

For a single mirrored smoke input use `sql-agent setup --source mirror --task analytics_engineering001`. If Drive is rate-limited, the alternative on a fresh checkout is `sql-agent setup --source mirror --split all`. This downloads checksum-verified databases from Harbor. Four missing IDs cause a nonzero exit after staging available tasks. The remaining tasks are runnable. Keep the two sources separate.

```powershell
sql-agent evaluate --split dev --limit 4 --variant v0
sql-agent evaluate --split dev --limit 4 --variant v1
sql-agent evaluate --split dev --limit 4 --variant v2
sql-agent evaluate --split dev --limit 4 --variant v3
sql-agent evaluate --split dev --limit 4 --variant v4
sql-agent evaluate --split test --variant v1
```

Use `--split all` for a separate full evaluation only if needed. The stored held-out run should be resumed rather than repeated. Save each printed run ID. After a pause, restore the same model, project and limits before resuming. Unavailable tasks and interrupted tasks are reconsidered. Completed records are skipped. Exact per-run request fingerprints reuse completed responses. A pending request of uncertain outcome blocks automatic replay. Inspect the provider history before starting an independent retry. A changed prompt or error message can create a new request. The runner does not promise exactly-once delivery over HTTP.

```powershell
sql-agent evaluate --resume RUN_ID
sql-agent evaluate --resume DEV_RUN_ID --rerun-failed
sql-agent score --run-id RUN_ID --only-missing --timeout 600
sql-agent report --run-id RUN_ID
sql-agent report --run-id V0_ID V1_ID V2_ID V3_ID V4_ID --output runs/comparison
```

Failed-task reruns start a new experiment. The optional `--defer-scoring` flag preserves predictions for a later score command. The score command never requests a model response. Report output defaults to the first run's report/ directory. A task status of passed only describes enabled local checks.

## Results

Development comparison on the first four scheduled IDs, of which three were available. Scores come from the upstream script on mirrored databases. This is a selection sample.

| Variant | Change | Correct | Local checks | Mean s | P95 s | Calls/task | Estimated USD |
|---|---|---|---|---|---|---|---|
| V0 | Instruction and model paths | 1/3 | 0/3 | 11.37 | 15.15 | 1.00 | 0.001737 |
| V1 | Add repository and schema context | 2/3 | 2/3 | 10.11 | 12.24 | 1.00 | 0.006728 |
| V2 | Add execution-guided repair | 2/3 | 2/3 | 23.27 | 39.94 | 2.00 | 0.015059 |
| V3 | Add deterministic verification | 2/3 | 2/3 | 34.82 | 47.03 | 3.00 | 0.025313 |
| V4 | Route planning and verification by complexity | 2/3 | 2/3 | 31.36 | 56.37 | 2.67 | 0.020074 |

V0 and V1 execute the proposed changes once for measurement, with no feedback. V1 gained one graded task over V0. The two-sided exact paired p-value is 1.0. The 95% Wilson interval for 2/3 is approximately 21%–94%. None of the more expensive policies added a correct task on this sample. **V1 remains the provisional default**. Choose V2 explicitly to enable bounded repair.

![Development credit, mean latency, requests and estimated cost](reports/comparison.svg)

The [experiment registry](reports/experiments.json), [paired comparisons](reports/paired.json), [repair audit](reports/repair_audit.json), [failure analysis](reports/failure_analysis.md), [latency](reports/latency_analysis.md) and [cost report](reports/cost_analysis.md) contain measurements. See [metric definitions](docs/metrics.md) for denominators.

### Expanded repair comparison

The [follow-up study](reports/followup.md) compares the first and selected V2 predictions on all eight available development tasks. Each side earned 2/8 upstream credits and one confirmed completion. Six tasks entered repair. Total calls rose from 8 to 21 and aggregate solver time from 130.28 to 252.53 seconds. No credited task changed status. The study shares the same first generation on each pair and gives limited evidence about future repair quality.

### Frozen held-out result

V1 attempted 56 of 59 scheduled IDs. Three inputs were absent from the mirror and four more projects were blocked during workspace staging. All 52 saved predictions were graded. The upstream evaluator credited **8/52 (15.38%)** with a 95% Wilson interval of 8.01% to 27.52%. This is a partial reproduction using mirrored data.

**Five of the eight credited files were identical to the starting database.** Only marketo001, qualtrics001 and tickit001 passed local checks, changed the database and received credit. In total nine tasks passed local checks. The most frequent local failures were unresolved references (15) and rejected SQL or Jinja (14). All five untouched controls passed the evaluator while all five empty controls failed. The three changed successes started at zero, giving **3/56 confirmed completions (5.36%)**. The [audit](reports/followup.md) explains the distinction and why corrected staging and compilation results leave the original evaluation intact.

Across the smoke test, matched runs and held-out evaluation, 85 Gemini requests used 445,758 reported input and 50,440 output tokens. The estimated standard-rate cost was USD 0.1871. There were no failed hosted requests. The local daily request limit was 400. Including the later paired comparison gives 106 requests, 677,285 tokens and USD 0.2490 estimated in total.

## Observability and HTTP API

`sql-agent dashboard` starts FastAPI and Uvicorn on http://127.0.0.1:8000. For a public example, read [the sanitized smoke trace](reports/sample_trace.jsonl). The page compares recorded scores, cost, latency, tokens, repairs and failure categories and lets you open individual task traces. Click Refresh to read new checkpoints. It uses no external web assets.

GET endpoints include /health, /runs, /runs/{run_id}, /runs/{run_id}/metrics and /runs/{run_id}/trace. The trace endpoint accepts an optional task query parameter. Read access is local and unauthenticated. Keep the service on loopback. POST /tasks/run is disabled unless SQL_AGENT_API_TOKEN is set in the server environment. Use a separate secret for that endpoint. It accepts known benchmark IDs only, runs synchronously and can spend the model budget.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/runs
$headers = @{Authorization = "Bearer $env:SQL_AGENT_API_TOKEN"}
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/tasks/run -Headers $headers -ContentType application/json -Body '{"task":"maturity001","variant":"v1"}'
```

## Limits and reproducibility

The offline suite passed 241 tests with 88.93% line coverage and one Starlette/AnyIO deprecation warning. CI verifies the frozen policies, paired report summaries and interactive explorer.

Measured on Windows 11 x64, 12 logical CPUs, Python 3.12.1, no local GPU inference. Versions are recorded in requirements.lock. Timings include model rate waits and varied during concurrent database downloads and scoring. The model endpoint does not guarantee deterministic output. The split seed applies only to data selection.

Static analysis misses dynamic Jinja, package-specific conventions and some aliases. The policy can reject valid projects. Heuristic verification cannot prove semantics. dbt executes code and the local process is not a hostile-code sandbox. See the [security boundary and provenance](docs/benchmark.md) before use. Traces and private workspaces should stay out of version control.

The original Spider2 study includes [the final report](reports/final_report.md) and [per-task measurements](reports/task_results.jsonl). With the original ignored run directories present, `python scripts/audit_repairs.py` replays only repaired development candidates and `python scripts/build_reports.py` rebuilds the curated tables and chart. With new run IDs use the report command instead.

Run `python scripts/scan_secrets.py` before publishing curated files. The check covers several known formats and cannot detect arbitrary credentials. Raw runs, upstream assets, .env and the virtual environment are ignored.

## References

[Spider 2.0 project](https://spider2-sql.github.io/) · [Pinned upstream code](https://github.com/xlang-ai/Spider2/tree/cafb867313aab4e674652054198f383cf4018943/spider2-dbt) · [Harbor dataset mirror](https://huggingface.co/datasets/harborframework/harbor-datasets/tree/cc72faa1c6953761b46ed65500f6d7c2d0605e16/datasets/spider2-dbt) · [Gemini API limits](https://ai.google.dev/gemini-api/docs/rate-limits)

## Reproduce the attribution and repair studies

With the saved local run directories, original ledger, pinned evaluator and matched database assets, run the following from the repository root with the virtual environment active. Scoring and replay use no model calls. The untouched control can take several minutes.

```powershell
sql-agent score --run-id 0aedbbe2b4cd --only-missing --controls --timeout 900
python scripts/audit_unchanged.py
python scripts/audit_workspaces.py
python scripts/audit_rejections.py
python scripts/build_reports.py
python scripts/compare_repair.py --run-id 04b7aa226714 --out reports/repair_dev
```

For a new independent development run, use `sql-agent evaluate --split dev --variant v2` and pass its printed run ID to `python scripts/compare_repair.py --run-id RUN_ID --out runs/RUN_ID/paired`. The evaluation command uses hosted requests. Updated dependency handling and provider variability can change the result. The [measurement guide](docs/metrics.md) defines the evidence fields.

## Reproduce the Spider2 development study

With the saved private runs and matched evaluator files, use the following offline commands. Run each command from the project root with the virtual environment active.

```powershell
python scripts/check_freeze.py
python scripts/audit_rejections.py
python scripts/compare_repair.py --run-id 02b2bef39265 --out reports/dev_v3/repair
python scripts/independent_check.py 2a04056bebd4 02b2bef39265 --out reports/dev_v3
python scripts/independent_check.py 0aedbbe2b4cd --out reports/historical_dev
```

For new development runs use `sql-agent evaluate --split dev --variant v1` and `sql-agent evaluate --split dev --variant v2`. These commands incur hosted usage. Substitute the new run IDs and a fresh output directory above. Always score the V2 first snapshots before computing independent repair effects. The release includes additional compatibility changes after the paired run. Refer to [the release policy](configs/frozen_v3.json) for version and exclusion details. Pass prospective IDs to `python scripts/check_freeze.py TASK_ID` to check for overlap with this development pool. The original split commands reproduce historical cohorts only.
