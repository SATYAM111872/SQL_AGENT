# Benchmark and inference boundary

## What is pinned

The [Spider2 repository](https://github.com/xlang-ai/Spider2/tree/cafb867313aab4e674652054198f383cf4018943) reports 68 DBT tasks. Its [subdirectory guide](https://github.com/xlang-ai/Spider2/blob/cafb867313aab4e674652054198f383cf4018943/spider2-dbt/README.md) says 69 examples. The checkout contains 69 project directories, but there are **68** entries in each of the task and evaluation JSONL files. We enumerate only the instruction file. No standalone directory is treated as a new test.

The upstream Docker image uses Python 3.11 and installs DuckDB and dbt-duckdb without exact version constraints. The implementation here uses Python 3.12, dbt-core 1.10.15, dbt-duckdb 1.10.0 and DuckDB 1.4.3. See the [upstream image](https://github.com/xlang-ai/Spider2/blob/cafb867313aab4e674652054198f383cf4018943/methods/spider-agent-dbt/spider_agent/images/spider_agent-image/Dockerfile). Our runner works directly on Windows or Linux. The Dockerfile is optional.

## Data acquisition

Run from the project root. A sparse clone goes into `data/upstream`. The expected tree below is relative to `spider2-dbt/`.

| Location | Role |
| --- | --- |
| examples/spider2-dbt.jsonl | Public instance_id, instruction and type |
| examples/ID/ | Project, models, schemas, macros, packages and starting DB |
| evaluation_suite/gold/spider2_eval.jsonl | Evaluation parameters, excluded from inference |
| evaluation_suite/gold/ID/ | Scoring database, excluded from inference |
| evaluation_suite/evaluate.py and eval_utils.py | Unmodified upstream grader |

The [upstream setup](https://github.com/xlang-ai/Spider2/blob/cafb867313aab4e674652054198f383cf4018943/spider2-dbt/setup.py) expects DBT_start_db.zip and dbt_gold.zip in the DBT root. The Drive option uses the two IDs in the guide, checks paths, then invokes that script. It refuses to invoke destructive cleanup over existing databases. Use a fresh checkout directory for the original archives. Keep the existing directory intact if changing sources.

Both Drive files returned download quota errors on 2026-12-31. The alternative is the [pinned Harbor mirror](https://huggingface.co/datasets/harborframework/harbor-datasets/tree/cc72faa1c6953761b46ed65500f6d7c2d0605e16/datasets/spider2-dbt). Only the environment database and tests/gold.duckdb are acquired, with individual SHA-256 checks against LFS metadata. The input SQL and instructions always come from Spider2. The mirror supplies 64 task directories. It omits biketheft001, chinook001, gitcoin001 and google_ads001. The setup command reports missing IDs and returns nonzero after preserving valid downloads. File identity against the Drive originals is unverified. Treat scores from this path as **upstream evaluator results on mirrored data**. Never combine them into an official leaderboard claim.

## Split and scoring

The split sorts unique project names after removing the last three digits, shuffles with Python Random(42) and assigns the first eight groups to development. This yields 9 development and 59 held-out tasks. The prefix groups siblings such as f1001 and f1002, but cannot detect every shared source or copied macro. Exact membership and order are in [splits.json](../configs/splits.json).

The initial experiment used the first four development IDs, including one missing input. The smoke attempt is separate. Only matched development runs enter the comparison. The selected variant, price assumptions, prompt digest and budgets are in [frozen.json](../configs/frozen.json). Database availability may delay inference. Only previously missing tasks are picked up after resume. The held-out policy makes one generation per input and never uses grades for repairs.

Inference gets an isolated project copy, a task-local copy of the starting DB, a generated profile and filtered metadata. No tool reads an arbitrary path requested by the model. The model gets no database samples by default. External DuckDB file access, extension autoinstall and anonymous usage tracking are disabled. The dbt child gets an allowlisted environment. It only accepts preselected dbt commands and validated selectors, and is terminated on timeout. Project hooks are dropped at the root, and unsafe patterns can reject a project. Local execution is **not an OS sandbox**. dbt macros are executable and static filtering cannot prove a project safe. Use only reviewed projects or a disposable environment without unrelated files, credentials or network access. The evaluator itself must have access to its own gold directory. Never serve the working tree or mount gold into an untrusted worker.

The [official evaluation script](https://github.com/xlang-ai/Spider2/blob/cafb867313aab4e674652054198f383cf4018943/spider2-dbt/evaluation_suite/evaluate.py) reads results_metadata.jsonl and intersects submitted and known IDs. Each submission uses one record with instance_id, answer_type set to file and answer_or_path set to prediction.duckdb. The file is placed in a subdirectory named by ID. All 68 tasks use duckdb_match. The grader compares selected tables and columns with task-specific ordering rules and numeric tolerances. It can award credit despite failed local checks. No cloud queries are needed, though the grader imports google-cloud-bigquery unconditionally.

Scoring runs in a separate process per saved prediction and records the trailing score/count summary. Grader output can contain evaluation parameters and is discarded. A missing database, failed evaluator or timeout is unscored. The upstream script itself maps some internal comparison exceptions to zero. Rejected patches can leave an unchanged database, and a partial dbt execution can leave some upstream tables materialized. Those saved predictions are graded as they stand. Read coverage, local execution and score together.

## Licensing

The [upstream MIT license](https://github.com/xlang-ai/Spider2/blob/cafb867313aab4e674652054198f383cf4018943/LICENSE) requires preservation of the copyright and permission notice when distributing copies or substantial portions. The [Harbor dataset card](https://huggingface.co/datasets/harborframework/harbor-datasets) lists Apache-2.0. Neither statement establishes blanket rights to all embedded projects or third-party database contents. Review source-specific terms before redistribution. This project excludes downloaded repositories, archives, databases, grader data and raw runs. Reports contain measurements and identifiers only.

## Staging and validation

Staging strips seed-only hooks from the copied configuration. The runner never runs seed jobs. Model hooks still trigger rejection. Plain YAML descriptions are treated as prose, while templated descriptions are scanned. For missing inputs, only literal references already present in SQL or model metadata can bind to same-named base tables in main. Configured physical identifiers can supply exact main source aliases. Declared model outputs, seeds and installed models are excluded. The generated models/_agent_inputs directory is reserved. These bindings assume the reviewed project's existing table is the intended input.

The dependency index resolves literal package refs, seeds, sources and configured ref variables. An available dbt manifest supplies compiled dependency edges. Unresolved or ambiguous proposal references and dependency cycles fail validation. Jinja parsing accepts a restricted set of literal calls, boolean flag branches and known installed macros with constrained arguments. SQLGlot checks the query shape. DuckDB also parses expanded model SQL before the agent runs it. Dynamic relation discovery and arbitrary macros remain unsupported.

The diagnostic scripts in scripts/audit_*.py and scripts/compare_repair.py operate after inference on saved evidence. Only the isolated evaluation process and post-run evaluator audit use expected databases. Audit output must stay outside generation context.

## DuckDB compatibility

On disposable copies, the agent can resolve literal package-scoped input references to existing raw tables. It never maps an absent declared output to its own table. Where an obsolete warehouse source duplicates an existing main source, only the redundant mapping with no tests or operational metadata is removed. The fallback dbt_utils subset implements two key conventions, column expansion, string typing and two data tests. It is installed only when the project references the package and the package is missing. For otherwise undefined length and accepted_range tests, small local macros enforce the declared constraints. These are limited compatibility implementations and may differ from particular upstream versions. Installed macros take precedence. The offline suite checks that deliberately bad rows still fail.
