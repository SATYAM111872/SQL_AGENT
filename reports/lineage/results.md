# Source mapping in V6

**The revised policy gained one strict Jaffle Shop match and held steady on Spider2.** All measurements are development results on previously inspected tasks. The original external result is still [1/5](../contracts/results.md). No unused test cohort was evaluated. V1 remains the general default and V6 remains single-pass.

Download [the interactive comparison](comparison.html) and open it locally to filter tasks by changed outcomes, missing strict matches, and local passes that failed the exact comparison.

## Hypothesis and results

The original prompt treated every documented column list as exhaustive. Staging YAML may document only tested columns. Downstream models can also rename raw fields. We tested whether explicitly identifying seed refs, following final projection names and retaining staging fields could improve complete outputs.

| Cohort and run | Scheduled | Attempted | Graded | Compiled / reached | Local checks | Upstream credit | Typed fields | Strict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Jaffle Shop baseline | 5 | 5 | 5 | 4/4 | 3 | N/A | 13/27 | 1 |
| Jaffle Shop revised | 5 | 5 | 5 | 5/5 | 5 | N/A | 24/27 | 2 |
| Spider2 baseline | 9 | 8 | 8 | 8/8 | 4 | 2 | 108/456 | 1 |
| Spider2 first trial | 9 | 8 | 8 | 7/7 | 2 | 2 | 99/456 | 1 |
| Spider2 revised | 9 | 8 | 8 | 7/7 | 4 | 2 | 108/456 | 1 |

Typed coverage requires a matching column name and DuckDB type on a successfully executed target. Missing targets contribute zero. Strict success requires complete schema equality, joint row equality including multiplicities, changed target execution and passing local checks. Spider2 also requires upstream credit and a failing starting control. The Jaffle Shop database contained no starting output tables. See the [original protocol](../../docs/contracts.md).

The revised Jaffle Shop run matched orders (99 rows) and stg_customers (100 rows) exactly. Both were cross-checked with Python row multisets. Customers and stg_orders each missed one expected field. Stg_payments had one type mismatch. Each of these three had the same row count as its reference and passed local checks. The new source map helped execution but still cannot infer every undocumented rename or transformation.

On Spider2 only maturity001 passed strictly. The first trial displaced context, with two fewer local passes on google_play002 and salesforce001. After observing that regression we changed the budget rule and repeated the full split. Source hints are now removed before they can displace the original SQL and schema context. They fit on two of eight Spider2 examples. The revised run recovered both local checks and the baseline typed coverage. inzight001 stopped at template validation before compilation, compared with a runtime failure in the baseline. biketheft001 remained unavailable. These results do not isolate provider variability from prompt effects.

## Cost and latency

| Run | Mean solver time | Requests | Reported tokens | Estimated USD |
|---|---:|---:|---:|---:|
| Jaffle Shop baseline | 8.06 s | 5 | 6,794 | 0.003385 |
| Jaffle Shop revised | 10.58 s | 5 | 8,198 | 0.003801 |
| Spider2 baseline | 15.48 s | 8 | 64,715 | 0.028051 |
| Spider2 first trial | 14.92 s | 8 | 70,147 | 0.028709 |
| Spider2 revised | 19.19 s | 10 | 65,685 | 0.027659 |

The three new runs used 23 requests, 144,030 reported tokens and an estimated USD 0.060169. Two HTTP 503 retries on inzight001 account for the extra requests. Failed-call usage is unknown. No generation repair was enabled. The shared project budget was 400 requests and USD 3 per Pacific day. Gemini 3.1 Flash-Lite ran at temperature zero. Measurements include concurrent local activity. The Jaffle Shop requests were checked against the saved request fingerprints after the budget change. All five were identical, so no duplicate generation was needed.

## Behavior and limitations

The contract now records exact seed and source expressions, upstream fields derived from explicit SQL projections, and shared identifier candidates. The parser follows simple CTE stars. It falls back to documentation for ambiguous or unsupported SQL. Same-named identifiers are join suggestions only. The staging rule applies to a uniquely identifiable seed or declared source for a stg_ model. Enforced models and recognized subset requests retain a fixed projection. The staging width check cannot prove that a field was renamed correctly or that all underlying fields were preserved. The contract does not access reference rows or schemas.

**Decision.** Retain the bounded source map in the opt-in contract workflow. The sample is small, previously inspected and highly correlated. The evidence does not justify enabling automatic repair or changing the default.

## Reproduce

The [original release](https://github.com/SATYAM111872/SQL_AGENT/tree/5c1ec2558a214edd36f5eb93d82e0172871d42d7) remains pinned. The new comparison uses its private Jaffle Shop inputs and isolated reference build. Use the original revision for preparation, then return to this revision for replay. Use the matching environment from [the setup guide](../../docs/contracts.md). With the saved private inputs and runs, these commands are offline.

```powershell
python scripts/check_freeze.py
python scripts/compare_lineage.py ab20a3bb5c94
$env:PYTHONPATH = 'src'
.\runs\fresh_env\Scripts\python.exe scripts/replay_reconstruction.py score
python scripts/lineage_report.py
```

For a new hosted comparison use `sql-agent evaluate --split dev --variant v6` and supply the new run ID to the comparison script with a new output folder. To repeat the reconstruction run, use the fresh environment with `scripts/replay_reconstruction.py infer --name lineage_repeat` followed by `score --name lineage_repeat`. The score command writes the latest development record to reports/lineage/reconstruction.json, so use a separate checkout to retain the archived report.

[Reconstruction cases](reconstruction.json) · [First Spider2 trial](spider_unbounded.json) · [Bounded Spider2 trial](spider.json) · [Release fingerprints](../../configs/lineage_release.json)
