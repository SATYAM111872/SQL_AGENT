# Evaluation results

Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.

| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |
|---|---|---|---|---|---|---|---|---|---|
| 09e4bfbb7979 | v2 | 1 / 1 | 1 | 0 | 0.00 | 35.92 | 35.92 | 4.00 | 0.012659 |
| 9cd1927180e2 | v0 | 3 / 4 | 3 | 1 | 33.33 | 11.37 | 15.15 | 1.00 | 0.001737 |
| 8a8e809b5470 | v1 | 3 / 4 | 3 | 2 | 66.67 | 10.11 | 12.24 | 1.00 | 0.006728 |
| f94e2d5da335 | v2 | 3 / 4 | 3 | 2 | 66.67 | 23.27 | 39.94 | 2.00 | 0.015059 |
| 25dd1bce8e19 | v3 | 3 / 4 | 3 | 2 | 66.67 | 34.82 | 47.03 | 3.00 | 0.025313 |
| 71f8a1c1d4f8 | v4 | 3 / 4 | 3 | 2 | 66.67 | 31.36 | 56.37 | 2.67 | 0.020074 |
| 0aedbbe2b4cd | v1 | 56 / 59 | 52 | 8 | 15.38 | 9.44 | 20.46 | 0.93 | 0.105529 |

### Attribution check

Execution attribution requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Independent confirmation also requires a separate full-output comparison.

- 09e4bfbb7979 attributed 0/1 attempts. Independent confirmations 0. Pending positive controls 0.
- 9cd1927180e2 attributed 0/3 attempts. Independent confirmations pending. Pending positive controls 0.
- 8a8e809b5470 attributed 2/3 attempts. Independent confirmations pending. Pending positive controls 0.
- f94e2d5da335 attributed 2/3 attempts. Independent confirmations pending. Pending positive controls 0.
- 25dd1bce8e19 attributed 2/3 attempts. Independent confirmations pending. Pending positive controls 0.
- 71f8a1c1d4f8 attributed 2/3 attempts. Independent confirmations pending. Pending positive controls 0.
- 0aedbbe2b4cd attributed 3/56 attempts. Independent confirmations 3. Pending positive controls 0.

- 09e4bfbb7979 had 0 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 9cd1927180e2 had 0 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 8a8e809b5470 had 2 credits with passing local checks. Credits on unchanged inputs totalled 0.
- f94e2d5da335 had 2 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 25dd1bce8e19 had 2 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 71f8a1c1d4f8 had 2 credits with passing local checks. Credits on unchanged inputs totalled 0.
- 0aedbbe2b4cd had 3 credits with passing local checks. Credits on unchanged inputs totalled 5.

Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.

## Reading the results

All runs use Gemini 3.1 Flash-Lite, temperature zero and the pinned upstream evaluator with Harbor database files. The original Drive archives were download-limited. This is a partial reproduction on mirrored assets. No leaderboard claim is made.

- The first V2 row is a separate smoke test on analytics_engineering001. The next five rows share the same ordered four development IDs. The last row is the frozen held-out run.
- V1 fixed maturity001 versus V0 and broke no scored development task. The exact paired p-value was 1.00 on three pairs. V2–V4 did not add a correct task. V1 had the fewest calls among policies with 2/3. Only V1 was applied to the held-out split.
- The split scheduled 59 held-out tasks. 56 were attempted, 52 graded and 8 credited (15.38%, Wilson 95% interval 8.01%–27.52%). Counting all attempts in the denominator gives 8/56 or 14.29%. Related tasks and incomplete coverage limit interpretation.
- 9 of 56 passed local checks. 3 earned evaluator credit and passed locally. 5 credited files were byte-identical to the starting database. Starting-database controls attribute 3 completions in 56 attempts. See the [follow-up audit](followup.md) for negative controls, structural replays and eight paired development results.
- The mirror lacked chinook001, gitcoin001, google_ads001. Workspace policy rejected synthea001, f1001, f1002, f1003 before generation. Every saved prediction received a score.
- No held-out results informed original selection. These tasks now count as development data after diagnostic inspection. Repeated evaluation of development IDs, changing network and CPU load, provider nondeterminism and the very small development sample prevent strong causal claims.
