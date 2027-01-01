# Input profiling and targeted revisions

On 47 new public models from six projects, all 47 generated targets changed, compiled and ran. **11/47 (23.40%) matched the full typed reference and all rows after casting.** The pre-cast selection scored 15/47 (31.91%). Keep the default unchanged. The 60% accuracy and 90% coverage targets were missed.

[Registered protocol](../../docs/context_protocol.md) | [Task-level scores](results.json) | [Run locally](../../docs/context.md)

## Prospective results

All stages include 47 scheduled, attempted and independently graded tasks. There is no official upstream score. Verification used the same named columns, DuckDB types and unordered duplicate-sensitive row comparison as the preceding study. Different projects prevent a direct estimate of improvement over that study.

| Policy stage | Strict | Exact schemas | Typed fields | Missing | Extra | Type errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial | 15 | 18 | 298/380 (78.42%) | 49 | 11 | 33 |
| After revision | 15 | 18 | 302/380 (79.47%) | 45 | 11 | 33 |
| After reversible casts | 11 | 15 | 297/380 (78.16%) | 45 | 11 | 38 |

One revision recovered four names in `int_crm__deals_enriched` without making the entire result correct. Nine verified conversions affected five models. The casts fixed two field types in `fct_agent_day`, which still had different rows. Seven conversions changed types that already matched the reference. This lost `dim_organizations`, `dim_customers`, `fct_orders` and `stg_products`. These were conflicts between the INTEGER declarations and BIGINT returned by the adapted source queries. A round trip can establish that values survived on this input. It cannot identify whether a declaration or a physical input type better reflects the intended result.

The 36 final misses comprise 18 name mismatches, 14 type mismatches with matching names and four row mismatches with matching schemas. Two projects account for 32 of the 47 tasks. Public training overlap is unknown. Every project in this cohort now counts as development data.

| Pinned project | Tasks | Strict | Typed fields |
| --- | ---: | ---: | ---: |
| [Kasuntharu/finance_dw](https://github.com/Kasuntharu/finance_dw/tree/5d66e8d44145e0b3275fadfae76504dbceb293f1) | 3 | 1 | 15/17 |
| [Lifewitdata/healthcare-benefits-analytics-engineering](https://github.com/Lifewitdata/healthcare-benefits-analytics-engineering/tree/e28816977f45f896c505833c26364482182cac9d) | 4 | 1 | 43/47 |
| [alwyndsouza/dbt-contracts-demo](https://github.com/alwyndsouza/dbt-contracts-demo/tree/7f1af20b11176c5db11b11e80280c0ee07ed99d2) | 6 | 0 | 32/44 |
| [jabrunin001/charge-contract](https://github.com/jabrunin001/charge-contract/tree/7f7eeea96135b039d65ca63a93eace71de1ee55f) | 2 | 2 | 8/8 |
| [kratos0722/contact-center-analytics](https://github.com/kratos0722/contact-center-analytics/tree/6733cfd1b216a3173d7f1d00dc88e1773cdee94f) | 21 | 6 | 122/144 |
| [rirts/saas-warehouse-dbt-duckdb](https://github.com/rirts/saas-warehouse-dbt-duckdb/tree/f10272baa5760c73d8c2f7cf723e343154e45052) | 11 | 1 | 77/120 |

The registered documentation split had 3/24 strict and 167/228 typed fields on the more detailed projects, versus 8/23 and 130/152 on the sparser ones. The groups differ in project and task composition. Length alone did not establish contract quality.

## Runtime and cost

Twenty-four generation requests and one repair used 49,305 tokens and an estimated $0.022446 total at configured rates. Mean completion time was 12.99 seconds per task, with a 10.53-second median. Both tasks in a pair were charged the full elapsed batch time through final verification. Summed batch time was 309.91 seconds, equivalent to 6.59 seconds per output at this concurrency. This meets the latency target. It does not imply a standalone request will finish in 6.59 seconds. Offline tests overlapped part of the run.

## Earlier debugging

Two development passes used the same four selected misses from the preceding study. Both recovered execution on `stg_events` and `stg_orders`, and both matched only `fact_flights` in full. The extra category, date and JSON profiling in the second pass did not improve the aggregate strict score. These examples were excluded from the prospective cohort.
