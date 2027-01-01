# Evaluation results

Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.

| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |
|---|---|---|---|---|---|---|---|---|---|
| 714fc37e482b | v9 | 8 / 9 | 8 | 1 | 12.50 | 24.40 | 32.70 | 1.75 | 0.051025 |

### Attribution check

Execution attribution requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Independent confirmation also requires a separate full-output comparison.

- 714fc37e482b attributed 1/8 attempts. Independent confirmations pending. Pending positive controls 0.

- 714fc37e482b had 1 credits with passing local checks. Credits on unchanged inputs totalled 0.

Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.
