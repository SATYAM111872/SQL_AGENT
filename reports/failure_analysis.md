# Failure analysis

Local termination reasons and evaluator mismatches by run. A failed dbt test can coexist with a passing grader score.

- 09e4bfbb7979 (v2) missing_column in 1/1, including analytics_engineering001.
- 9cd1927180e2 (v0) missing_database in 1/4, including biketheft001.
- 9cd1927180e2 (v0) missing_column in 3/4, including lever001, maturity001, analytics_engineering001.
- 8a8e809b5470 (v1) missing_database in 1/4, including biketheft001.
- 8a8e809b5470 (v1) missing_column in 1/4, including analytics_engineering001.
- f94e2d5da335 (v2) missing_database in 1/4, including biketheft001.
- f94e2d5da335 (v2) missing_column in 1/4, including analytics_engineering001.
- 25dd1bce8e19 (v3) missing_database in 1/4, including biketheft001.
- 25dd1bce8e19 (v3) test in 1/4, including analytics_engineering001.
- 71f8a1c1d4f8 (v4) missing_database in 1/4, including biketheft001.
- 71f8a1c1d4f8 (v4) repeated_failure in 1/4, including analytics_engineering001.
- 0aedbbe2b4cd (v1) incorrect_ref in 15/59, including hubspot001, workday001, workday002.
- 0aedbbe2b4cd (v1) compile in 7/59, including divvy001, xero001, mrr001.
- 0aedbbe2b4cd (v1) test in 3/59, including netflix001, reddit001, provider001.
- 0aedbbe2b4cd (v1) semantic_or_output_mismatch in 6/59, including playbook001, playbook002, superstore001.
- 0aedbbe2b4cd (v1) unsafe in 14/59, including app_reporting001, app_reporting002, activity001.
- 0aedbbe2b4cd (v1) missing_database in 3/59, including chinook001, gitcoin001, google_ads001.
- 0aedbbe2b4cd (v1) unsafe_project in 4/59, including synthea001, f1001, f1002.
- 0aedbbe2b4cd (v1) missing_table in 2/59, including pendo001, tpch002.
- 0aedbbe2b4cd (v1) syntax in 2/59, including tickit002, flicks001.
- 0aedbbe2b4cd received credit for byte-identical starting databases on divvy001, mrr001, mrr002, retail001, quickbooks003.

## Controlled development comparisons

All three V0 attempts failed locally with missing columns. For example, lever001 referenced a key absent from the posting relation. Adding repository and schema context in V1 reduced terminal missing-column failures from three to one. The graded count increased from one to two. All three unchanged development databases scored zero in a separate control. A partially materialized dependency can earn credit even if a downstream model fails.

On analytics_engineering001 the model assumed a customer ID on the purchase orders source. The V2 experiment supplied binder and test errors. It progressed from a failing model to tests exposing duplicate grain and missing fields, but the grade stayed zero. V3 checked declared columns and uniqueness. The verifier flagged omitted columns on lever001, and three more requests eventually cleared local checks. Its initial and selected predictions both scored one. V4 combined routing and planning. It stopped on a repeated failure on the purchase-order task. Planning alone is not isolated by this comparison.

The offline replay in repair_audit.json rebuilt the first candidates of four repaired development cases and graded them separately. Zero cases gained credit and zero lost credit. Only one initially credited case was exposed to repairs. The sample cannot establish a safe regression rate. V1 remains the provisional default. Other variants remain optional.

## Held-out observations and future tests

The counts above reflect final local reasons, including failures that the upstream grader credited. Static rejection may reflect unsupported Jinja or non-query syntax. Invalid references can reflect package dependencies absent from literal ref discovery. Some projects were rejected before inference by the project-content policy. A successful execution with a zero score can also indicate wrong grain, filters, output relation or joins. No gold rows were examined to diagnose these cases.

The [latest development report](development.md) documents the subsequent paired study. The [follow-up audit](followup.md) measures revised dependency discovery, validation and staging against these historical failures. Its offline compile results leave the frozen scores unchanged.
