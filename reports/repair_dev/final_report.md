# Evaluation results

Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.

| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |
|---|---|---|---|---|---|---|---|---|---|
| 04b7aa226714 | v2 | 8 / 9 | 8 | 2 | 25.00 | 31.57 | 55.43 | 2.62 | 0.061947 |

### Attribution check

Confirmed completion requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Ungraded cases remain unconfirmed.

- 04b7aa226714 confirmed 1/8 attempts. Pending positive controls 0.

- 04b7aa226714 had 1 credits with passing local checks. Credits on unchanged inputs totalled 1.

Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.
