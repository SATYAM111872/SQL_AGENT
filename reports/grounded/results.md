# Grounded agent evaluation

[Interactive explorer](explorer.html) · [Method and reproduction](method.md) · [Paired records](paired.json) · [Transfer records](transfer.json)

## Paired development result

The agent **gained five exact matches and lost none** across the 30 models used for development. All five gains came from staging models. Recovery of incomplete projections improved, with an accompanying rise in extra fields. The general CLI default stays V1.

| Metric | Archived V6 | Grounded |
|---|---:|---:|
| Scheduled / attempted / graded | 30 / 30 / 30 | 30 / 30 / 30 |
| Requested files changed | 30 | 30 |
| Compiled | 30 | 30 |
| Executed | 28 | 29 |
| Complete typed schemas | 8 | 14 |
| Exact schemas and rows | 7 (23.3%) | 12 (40.0%) |
| Correctly named and typed fields | 204/295 (69.2%) | 232/295 (78.6%) |
| Missing / wrong type / extra | 65 / 26 / 3 | 35 / 28 / 19 |
| Requests / tokens | 30 / 78,859 | 34 / 97,002 |
| Mean seconds | 11.60 | 13.22 |
| Estimated model cost per task | $0.001061 | $0.001323 |

The strict check requires a changed target, successful dbt execution, the complete named schema with matching types, and both directions of a duplicate-preserving row comparison. Neither study has an official upstream grader. There is no partial credit for compiling or returning a subset of the expected columns.

### What changed

| Segment | V6 strict | Grounded strict | V6 typed fields | Grounded typed fields |
|---|---:|---:|---:|---:|
| Revenue operations | 0/3 | 3/3 | 11/19 | 19/19 |
| Healthcare claims | 5/11 | 6/11 | 144/164 | 140/164 |
| YouTube analytics | 2/7 | 3/7 | 26/44 | 37/44 |
| SaaS analytics | 0/9 | 0/9 | 23/68 | 36/68 |

- **Partial documentation.** On 13 models flagged by the planner, missing fields dropped from 50 to 25. Extra fields increased from 3 to 19. A wider input is useful evidence, but some source attributes should be renamed or omitted.
- **Dates.** All three models with a detected date format executed. Only the channel dimension matched in full. The video dimension returned the expected schema with different rows. Daily video metrics had six type mismatches.
- **Selective repair.** First proposals matched 10/30 and covered 216/295 fields. Four retries recovered two models, deals and members. That is 2/4 among triggered failures and 2/20 across all initial misses. No initial success regressed, and no correct first proposal was retried. These observations do not establish general repair safety.
- **Remaining errors.** A set operation with unequal column counts prevented one model from executing. Of the 29 executed outputs, 15 missed the complete typed schema and two had the right schema with different rows. Increased coverage did not yield any exact SaaS matches.

## Additional transfer check

The same frozen policy matched **3 of 17 models (17.6%)**. All 17 were scheduled, attempted, changed, compiled, executed and graded. Only three had complete typed schemas. All three of those also matched the rows. Two repair attempts added one correctly typed field and no exact matches.

| Additional repository | Strict | Typed coverage |
|---|---:|---:|
| dbt-duckdb | 0/5 | 21/38 |
| jaffle-shop | 3/12 | 47/85 |
| Total | 3/17 | 68/123 (55.3%) |

Across this cohort, 49 required fields were missing, six had incorrect types, and 11 extra fields were emitted. Twenty requests used 32,233 tokens. Mean latency was 13.92 seconds and mean estimated model cost was $0.000762. The Jaffle Shop project uses different fixtures from an earlier project with a similar theme. There is no paired V6 baseline on these 17 models.

## Interpretation

Both runs met the compilation, execution, mean latency and mean cost targets. Both fell short of 60% strict correctness and 90% typed coverage. The 40% development result should not be quoted as expected accuracy on an unfamiliar repository. The most important remaining gap is determining the intended field set when neither YAML nor the raw input names specify the transformation. Use complete contracts when available, and review inferred mappings before relying on the output.

All 149 offline tests passed with 86.94% package statement coverage. Test coverage measures engineering reliability separately from task accuracy. Reference queries, input datasets and API credentials are excluded from the published measurements.
