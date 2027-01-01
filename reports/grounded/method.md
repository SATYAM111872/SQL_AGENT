# How to reproduce the grounded agent study

## Policy

The `grounded` CLI option builds on V6. It resolves a staging name against physical input tables, trying the full entity name before the suffix of a namespaced model. A single unambiguous wider input can make a short YAML projection a required subset. An enforced contract or a recognized explicit field restriction takes precedence. The model receives the primary relation, unmapped source attributes and guidance on renaming, types and grain. The original V1 CLI default is unchanged.

A read-only DuckDB connection profiles at most 12 date-like text columns, each on a prefix of at most 4,096 rows. The prompt includes only formats that parsed all nonblank values in that prefix. It keeps multiple possible formats when dates are ambiguous. The profiler ignores target relations and views. This cannot guarantee later rows have the same format.

After dbt executes, the policy checks required columns, explicit types, declared uniqueness and null constraints. In partial mode, a result containing only the declared fields triggers a review. An extra field alone does not establish completeness. The agent may make one repair on supported local evidence. Both the original candidate and the selected candidate are saved. The grader never feeds repair prompts.

**Limitations.** A wider source can contain metadata or sensitive attributes that should stay private. Inspect the proposed output, especially when a declaration lists only tested fields. Enforce a complete dbt contract when unrestricted additions are inappropriate. Name heuristics cannot determine all intended aliases or precise types. The generator does not receive samples of raw rows. Runtime diagnostics, database schemas and repository documentation may still contain sensitive text. Use trusted local projects and review data before sending requests to a hosted model.

## Paired development comparison

The [earlier benchmark](../public_models/method.md) defined 30 tasks across four public dbt projects. We used its original input data, requests and reference grader. We studied the previous errors and input documentation before implementing this policy. All 30 now count as development data. The baseline is the archived V6 run, with the same configured Gemini model and pricing. Provider revisions, load and quota waits may differ between runs.

The [policy lock](../../configs/grounded_release.json) pins the source, configuration, runner, cohort, baseline and reference grader. The grader recomputes both first and selected candidates against the same expected result. A gain or loss compares the selected output against V6 on the identical model. Recovery compares the first proposal with the selected proposal. A failure to run gets zero covered columns.

## Transfer check

We froze the agent before selecting the [additional models](../../configs/transfer.json). We inspected compatibility, fixture inventories and macro forms before generation. No predictions or grades were used in selection. These public projects supply different SQL implementations and CSV fixtures. The new cases are related to prior e-commerce examples. They are not evidence of generalization across unrelated domains.

- [hoangcodeit/dbt-duckdb](https://github.com/hoangcodeit/dbt-duckdb/tree/558653296d398cc2b9cda2e2bf84a7ea7455fc5b) contributed five eligible models.
- [dbt-labs/jaffle-shop](https://github.com/dbt-labs/jaffle-shop/tree/5beb145b00f5465ec759cfcdd9745e858818cf95) contributed twelve. It differs from the previously studied jaffle_shop_duckdb fixtures. The date spine was excluded before inference because its macro was unsupported.

The same loader builds model references from direct upstream inputs. The transfer adapter handles literal cents conversions, day truncation and two-column surrogate keys in reference queries. It does not run arbitrary third-party Jinja. A model sees its task, project settings, public column documentation and upstream schema. It does not receive target SQL, target results or an inferred answer schema. Ground truth is an adapted DuckDB execution of the published SQL. There is no official upstream score. Treat this cohort as development data after this run.

## Commands

Use a Python 3.12 environment with the README dependencies. The following checks require no API key or downloads.

```powershell
python scripts/check_freeze.py
python scripts/score_grounded.py verify
python scripts/grounded_report.py --check
python -m pytest -q
```

For an independent rerun, use a clean checkout and the pinned model configuration with your Gemini key. The following commands download public archives, build references, perform hosted inference and regenerate the reports. Generated SQL, latency and observed scores can differ. Original historical studies can be rerun from commit `014a935`. The archived source hashes remain unchanged.

```powershell
python scripts/fetch_public.py
python scripts/rebuild_grounded.py
python scripts/grounded_study.py infer
python scripts/score_grounded.py paired
python scripts/transfer_study.py fetch
python scripts/transfer_study.py prepare
python scripts/transfer_study.py infer
python scripts/score_grounded.py transfer
```

The [review follow-up](../review/results.md) adds the second stage and regenerates the combined HTML. The JSON files contain per-task measurements. The offline HTML embeds only those measurements and works without a web server. Regenerating it will replace the local copy. Running costs are estimates from configured input and output prices, excluding local compute. Timings include model quota waits and dbt checks, excluding preparation and reference grading. Some inference overlapped with local tests and verification.
