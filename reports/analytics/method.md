# Custom analytics evaluation

## Scope

The two public input datasets come from [Chinook](https://github.com/lerocha/chinook-database) and [Northwind SQLite](https://github.com/jpwhite3/northwind-SQLite3). We authored 15 requests per database and generated two dbt project templates with a fresh workspace per request. Neither source repository supplies the tasks or grades. These single-model tasks include explicit names, types and grain. They measure SQL generation given a specification. They offer little evidence on complex dbt dependency resolution, missing requirements or independent multi-repository generalization.

The [task list](../../configs/analytics.txt), input hashes in the [runner](../../scripts/analytics.py), V9 code, model and settings were frozen before generation. We wrote the [SQLite reference queries](../../scripts/analytics_reference.sql) separately during the run, before grading. Only the task, project metadata and input catalog reach generation. No reference data is staged in the dbt workspace. V9 may make one repair after a supported local failure. No benchmark feedback is available to it. V1 remains the general default. Treat this entire collection as development data after publication.

## Scoring

- Require a changed target file and successful dbt execution for that named node. Compilation and local checks are recorded separately. The projects contain no authored dbt data tests.
- Match all ordered, case-sensitive column names and DuckDB types. Count covered name and type pairs separately. Compare complete rows with duplicate counts, ignoring row order. The independent engine reads the original SQLite files. Dollar inputs convert to whole cents and dates use calendar months where requested.
- Include every scheduled task. Stop scoring on incomplete runs. A zero denominator stays undefined. No upstream grader exists for this collection.
- Compare the first candidate to the selected output. Recovery divides newly correct results by initially incorrect results. Regression divides newly incorrect results by initially correct results. The policy can leave a good result alone. This is different from the risk of forcing repair on correct SQL.
- Separately replay proposals 1, 4, 7, ..., 28 with a projection wrapper that cycles through dropping the last column, casting it to DOUBLE, renaming it and referencing a nonexistent column. The starting proposal is local. Only repairs use the provider. This diagnostic reuses ten tasks and measures controlled failures only. Its latency and cost are separate.
- Times span each agent invocation, including quota waits, workspace creation, inference and dbt. Setup and offline grading are excluded. USD estimates multiply token counts by configured input/output prices. They exclude local compute and are not billing records.

## Reproduce

Use Python 3.12 and the repository setup in the [README](../../README.md). From a clean checkout with the same provider settings, run the following in PowerShell. The first command checks sanitized reports offline. The remaining steps need public datasets, and inference and repair need a Gemini key. A changed download fails the SHA-256 check. Keep runs and input files out of Git.

```powershell
python scripts/reproduce_analytics.py verify
New-Item -ItemType Directory -Force data/analytics
Invoke-WebRequest -Uri https://raw.githubusercontent.com/lerocha/chinook-database/master/ChinookDatabase/DataSources/Chinook_Sqlite.sqlite -OutFile data/analytics/music.db
Invoke-WebRequest -Uri https://raw.githubusercontent.com/jpwhite3/northwind-SQLite3/main/dist/northwind.db -OutFile data/analytics/store.db
python scripts/reproduce_analytics.py prepare
python scripts/analytics.py infer
python scripts/score_analytics.py
python scripts/analytics_faults.py
python scripts/score_analytics.py --faults
python scripts/reproduce_analytics.py verify
```

The offline check recalculates totals and validates task coverage and completion evidence. Independently reproducing row comparisons requires the private run artifacts or a new generation run. Hosted generation may vary. Neither new runs nor repeated scoring create more independent tasks.
