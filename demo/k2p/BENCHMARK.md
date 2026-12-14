# K2P best-set benchmark: one Savant request vs per-paper screening

- Corpus: 214 papers, 3,795,109 tokens (cl100k), one request.
- Reference: 580 distinct (channel, location) pairs with own-data evidence that per-paper Savant screening (~25 papers per request, 2507 papers screened) found in these papers.
- One-request extraction: 81 findings; recovers 65/580 reference pairs (11%).
- Old demo subset (first 3.8M of the 1000-paper set): 230 papers, 250 reference pairs.

Recovered pairs by channel:

| channel | pairs | recovered |
|---|---|---|
| KCNK2 | 114 | 12 |
| KCNK3 | 74 | 6 |
| KCNK9 | 65 | 9 |
| KCNK1 | 61 | 7 |
| KCNK5 | 52 | 8 |
| KCNK4 | 43 | 5 |
| KCNK10 | 39 | 5 |
| KCNK18 | 26 | 4 |
| KCNK6 | 21 | 0 |
| KCNK12 | 19 | 2 |
| KCNK16 | 16 | 4 |
| KCNK13 | 14 | 0 |
| KCNK15 | 14 | 1 |
| KCNK17 | 13 | 2 |
| KCNK7 | 9 | 0 |
