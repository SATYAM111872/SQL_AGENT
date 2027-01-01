# Single-proposal trial protocol

Freeze before the first prospective request. Use all 47 earlier tasks for development and all 35 newly eligible models from seven different repositories for the prospective comparison. Both evaluations reconstruct one documented dbt model at a time from materialized direct inputs. These are public tasks, so provider training overlap is unknown. Models within a repository may share data or be downstream consumers of each other. No prediction, feedback or grade transfers between tasks.

| Arm | Generation | Postprocessing |
| --- | --- | --- |
| A | Grounded first proposal | None |
| B | A plus downstream field requirements and column tests in the prompt | None |
| C | Reuse A | Reversible casts to explicitly declared types |
| D | Reuse B | Same cast policy |

A and B each have one generation, zero LLM repairs. Count provider retries. Alternate which runs first by prospective manifest index. On development use archived A first attempts, including failures. Use public tests and unambiguous consumer field names, never the target body, target relation, reference types or reference rows. The type check can only examine generated rows and public declarations. Keep the original on rejection. Complete both arms and type decisions before grading a cohort. No replacement, case removal, tuning or per-task oracle selection.

Primary comparison is D versus A. Measure B versus A and D versus C for planning, C versus A and D versus B for casts. Also compare D with the historical reviewer on development, including costs for discarded edits. Latency is wall time including local execution and quota waits, excluding cohort setup and grading. Historical first-attempt timing ends before checkpoint copying. Report scheduled, attempted, graded, strict, exact schemas, expected fields with correct name and DuckDB type, type mismatches, extras, omissions, compile/run, requests, tokens and estimated USD. No official credit exists. Strict requires a changed target with successful execution and exact column names, types and duplicate-sensitive unordered rows on the supplied inputs using the frozen public grader.

Targets are at least 60% strict, 90% typed field coverage. Keep the default unchanged unless D improves both primary metrics over A on both cohorts, meets both targets on fresh tasks and reduces mean time versus the developer cohort reviewer. There is one stochastic pair per task. Report wins and losses even when the net effect is zero. Treat this cohort as development after the first reveal.
