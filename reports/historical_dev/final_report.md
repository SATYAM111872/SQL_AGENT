# Evaluation results

Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.

| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |
|---|---|---|---|---|---|---|---|---|---|
| 0aedbbe2b4cd | v1 | 56 / 59 | 52 | 8 | 15.38 | 9.44 | 20.46 | 0.93 | 0.105529 |

### Attribution check

Execution attribution requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Independent confirmation also requires a separate full-output comparison.

- 0aedbbe2b4cd attributed 3/56 attempts. Pending positive controls 0.

- 0aedbbe2b4cd had 3 credits with passing local checks. Credits on unchanged inputs totalled 5.

Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.
