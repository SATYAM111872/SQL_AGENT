# Latency

Mean wall time per attempted task in seconds, excluding scoring. Tool time includes dbt.

- 09e4bfbb7979 (v2) mean 35.92, median 35.92, p90 35.92, p95 35.92, LLM 10.28, dbt 22.73.
- 9cd1927180e2 (v0) mean 11.37, median 9.31, p90 14.50, p95 15.15, LLM 2.04, dbt 8.09.
- 8a8e809b5470 (v1) mean 10.11, median 9.62, p90 11.95, p95 12.24, LLM 2.00, dbt 6.84.
- f94e2d5da335 (v2) mean 23.27, median 14.64, p90 37.13, p95 39.94, LLM 5.90, dbt 12.53.
- 25dd1bce8e19 (v3) mean 34.82, median 46.83, p90 47.00, p95 47.03, LLM 7.48, dbt 19.82.
- 71f8a1c1d4f8 (v4) mean 31.36, median 19.06, p90 52.23, p95 56.37, LLM 5.58, dbt 13.57.
- 0aedbbe2b4cd (v1) mean 9.44, median 8.56, p90 16.66, p95 20.46, LLM 2.29, dbt 3.44.

## Interpretation

Wall times include request throttling and local execution, excluding the separate scoring process. The first evaluator pass on divvy001 timed out after 300 seconds. Rescoring the saved file with a 600-second timeout finished in 395 seconds without repeating inference. The held-out policy averaged 0.088 s for repository inspection and 0.051 s for metadata per attempted task, including early exits. Downloads and other processes ran concurrently. The measurements are unsuitable for hardware-normalized comparisons. Local fixture tests ran on Windows 11 x64 with 12 logical CPUs and Python 3.12.1.
