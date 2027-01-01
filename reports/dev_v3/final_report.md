# Evaluation results

Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.

| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |
|---|---|---|---|---|---|---|---|---|---|
| 2a04056bebd4 | v1 | 8 / 9 | 8 | 2 | 25.00 | 15.57 | 19.85 | 1.00 | 0.024970 |
| 02b2bef39265 | v2 | 8 / 9 | 8 | 2 | 25.00 | 33.73 | 57.28 | 2.75 | 0.067240 |

### Attribution check

Execution attribution requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Independent confirmation also requires a separate full-output comparison.

- 2a04056bebd4 attributed 1/8 attempts. Independent confirmations 0. Pending positive controls 0.
- 02b2bef39265 attributed 2/8 attempts. Independent confirmations 0. Pending positive controls 0.

- 2a04056bebd4 had 1 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 02b2bef39265 had 2 credits with passing local checks. Credits on unchanged inputs totalled 0.

Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.
