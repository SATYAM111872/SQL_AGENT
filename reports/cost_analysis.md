# Usage

Estimated USD from reported token counts. Failed calls without usage have unknown cost. No billing data.

- 09e4bfbb7979 (v2) used 4 requests, 33423 input and 2869 output tokens. Estimate USD 0.012659.
- 9cd1927180e2 (v0) used 3 requests, 1388 input and 927 output tokens. Estimate USD 0.001737.
- 8a8e809b5470 (v1) used 3 requests, 19237 input and 1279 output tokens. Estimate USD 0.006728.
- f94e2d5da335 (v2) used 6 requests, 44384 input and 2642 output tokens. Estimate USD 0.015059.
- 25dd1bce8e19 (v3) used 9 requests, 68324 input and 5488 output tokens. Estimate USD 0.025313.
- 71f8a1c1d4f8 (v4) used 8 requests, 56009 input and 4048 output tokens. Estimate USD 0.020074.
- 0aedbbe2b4cd (v1) used 52 requests, 222993 input and 33187 output tokens. Estimate USD 0.105529.

## Assumptions and budget

The [Gemini pricing page](https://ai.google.dev/gemini-api/docs/pricing) listed USD 0.25 per million input and USD 1.50 per million output tokens on 2026-12-31. These are standard text prices, without free credits or discounts. Thinking tokens are included in reported output.

The separate smoke, five development comparisons and frozen holdout used 85 requests, 445,758 input and 50,440 output tokens (496,198 total). The estimate is USD 0.1870995. There were 0 failed requests and 0 rate-limit responses. Local request utilization was 85/400. One project budget was used. Other users' traffic and actual billed cost are unknown.

The smoke used four calls. A preflight scenario of 68 tasks × 5 variants × 2 calls would require 680 calls before retries, beyond the daily cap. Only a matched development slice and one frozen held-out policy were run. The scorer and scripted fixtures make no hosted calls. This original total excludes the [subsequent development comparison](followup.md).
