# Preserving input widths and learning staging types from peer models

**The revision helped on development data. The smaller prospective check showed no improvement.** Keep this policy optional. Select `--review-types` with `sql-agent-plan --profile --generate` to use it. The [profile guide](../../docs/context.md) explains the required inputs and the private artifacts.

## Development replay

The [preceding trial](results.md) exposed a conflict between raw input widths and YAML types. The revised policy leaves directly selected integers at their original width when the declaration would narrow them. It records the conflict. This output may fail a project contract. The CLI flags the disagreement for review. Never assume a successful reconstruction grade certifies compatibility with an enforced dbt contract.

For a direct, undeclared staging field the policy can infer an unambiguous peer declaration for the same name. Identifier and surrogate key suffixes are excluded. Duration-unit inference requires four distinct authored fields using INTEGER and at least 80% agreement for the unit. Supported changes must pass the earlier value, rebuild and full row preservation checks. The development policy was refined after checking direct projections and project-root resolution. The earlier blind results remain unchanged.

All 129 development tasks were scheduled, replayed and independently graded, reusing saved scores for unchanged SQL. There were no new model calls. No official upstream score exists. Each row compares the earlier type pass with the revised type pass on the same pre-cast proposals.

| Development cohort | Strict before | Strict after | Fields before | Fields after | Fixed | Lost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original 47 | 17 | 17 | 315/418 | 315/418 | 0 | 0 |
| Planning 35 | 14 | 13 | 211/282 | 209/282 | 0 | 1 |
| Context 47 | 11 | 20 | 297/380 | 313/380 | 9 | 0 |
| Total | 42/129 | 50/129 | 823/1080 | 837/1080 | 9 | 1 |

The 47 context cases rose to 42.55% strict and 82.37% typed coverage. The loss was a product staging model where narrowing the identifier had agreed with the reference. The new policy still misses many intended fields and cannot infer arbitrary business logic. See [all selections](width.json).

## Secondary prospective check

The [protocol](../../docs/replication_protocol.md) froze 16 tasks across [six projects](../../configs/replication_pool.json) before inference. A cap of eight per project allowed eight cross-project pairs within the daily request limit. Three of 19 eligible tasks were outside the sample. The sample is small and several projects use similar commerce concepts. It cannot replace the primary trial. All included tasks now count as development data.

**16 scheduled, 16 attempted, 16 changed, 16 compiled, 16 executed, 16 independently graded.** No upstream score exists. Both stages returned 3/16 strict (18.75%), 6/16 exact schemas and 91/109 typed fields (83.49%). There were two missing fields, zero extras and 16 type errors. The policy applied no casts. The first-proposal and final results are identical. The targets of 60% strict and 90% typed coverage remain open.

The eight requests used 14,252 tokens at an estimated $0.006941. Full mean completion time was 11.42 seconds per task, charging each member the entire elapsed pair time. See the [per-task evidence](replication.json).

## Reproduction

Run `python scripts/score_width.py --verify` and `python scripts/score_replication.py --verify` offline for consistency checks. The first replay requires all prior private runs to re-execute. With those runs present and no width outputs, use `python scripts/review_width.py` followed by `python scripts/score_width.py`.

To repeat the smaller trial on a clean checkout with configured provider access use the following commands. The inference step consumes provider quota.

```powershell
python scripts/replication.py fetch
python scripts/replication.py prepare
python scripts/replication.py infer
python scripts/score_replication.py
```
