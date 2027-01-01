# What project-specific decimal conventions changed

**This is a development replay.** The 16 most recently inspected tasks improved from 3 to 7 strict matches and from 91 to 95 of 109 typed fields. All four gains came from one repository. No new held-out estimate is available for this rule.

[Full comparison](currency.json) | [Previous type policy and independent scores](width.md) | [Profiling guide](../../docs/context.md)

## Decision

In the secondary replication, fields that represented monetary amounts frequently had the correct name but a floating-point type. Choosing a decimal precision from the reference result would leak the answer. Instead the agent requires an unambiguous DECIMAL type from monetary fields in physical inputs or literal casts in other project models. The replay excluded the SQL of every evaluated model from the example set. In the commerce project, an unselected supplies model supplied the convention. The agent never runs example SQL.

A broad trial changed both staging and derived models. This lost the previously correct `order_items` model and reduced overall typed coverage. The narrower trial considers only floating-point fields in `stg_` models. It preserves existing decimals and skips explicitly typed columns. Every accepted change requires a reversible conversion for all observed values and a successful dbt rebuild with the same rows and multiplicities after casting back. Even a valid conversion can overflow on future data.

## Measurements

Both replays used the same 145 scheduled, attempted and graded development tasks across four archived cohorts. They reused independently graded outputs for unchanged SQL and rebuilt and regraded modified outputs. The cohorts use different generation policies. The pooled numbers describe the effect of a local transformation on saved predictions. They cannot estimate how a single end-to-end agent will perform on new projects.

| Replay | Strict matches | Correct fields | Type mismatches | Fixed | Lost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prior width policy | 53/145 | 928/1189 | 85 | n/a | n/a |
| Broad monetary conversion | 56/145 | 920/1189 | 93 | 4 | 1 |
| Staging floating point only | 57/145 | 932/1189 | 81 | 4 | 0 |

| Development cohort | Strict after | Typed fields after |
| --- | ---: | ---: |
| Original 47 | 17/47 | 315/418 |
| Planning 35 | 13/35 | 209/282 |
| Context 47 | 20/47 | 313/380 |
| Secondary 16 | 7/16 (43.75%) | 95/109 (87.16%) |

Across the staging replay, 144 outputs compiled, 142 ran and 73 had matching schemas. The four fixes were `stg_order_items`, `stg_products`, `stg_kiosk_sales` and `stg_orders` in [onto-datamodel](https://github.com/RicardoAGL/onto-datamodel/tree/853e1f6a33893639e2c6996a9f69a9457a9b67f2). There were zero additional model calls. The local pass took 40.85 seconds in total, excluding original generation and reference grading. There is no official upstream credit. The correctness targets remain unmet.

## Try it

Use `--money-types` with `--profile --generate` on staging models. Optionally name an existing model with `--currency-example`. The CLI reads that model locally, without sending its SQL to the provider. Choose trusted models with the same currency representation. Conflicting precisions disable the cast. The policy is optional and is independent of `--review-types`.

```powershell
sql-agent-plan --project ./shop --database ./inputs.duckdb --model stg_orders --input raw_orders --objective "Stage all orders and preserve the store currency convention" --profile --generate --money-types --currency-example stg_supplies --output ./runs/shop-orders
```

Run `python scripts/score_currency.py --verify` to audit the committed totals and pairs offline. For an actual replay with the earlier private workspaces, run `python scripts/currency_study.py` followed by `python scripts/score_currency.py`. Neither command requests model inference.
