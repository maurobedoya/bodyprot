# Potassium channels: 10,000 papers → best 244 (Savant triage, 2026-12-13)

## Result

- Input: 10,000 open-access papers on potassium-channel localization (`03_kchannels`), 167,347 pages, 215M tokens.
- Savant read every paper (~20 per request) and listed each localization the paper shows with its own data:
  2,946 papers have own-data localizations, giving 4,070 distinct (channel subunit, location) pairs over 95 subunits.
- Selected set (`05_kchannels_best/pdfs`): **244 papers, 3.80M tokens (fits one 4M request), 3,174 pages, 1 GB**.
  It covers **1,294 of the 4,070 pairs and 88 of the 95 subunits**. The naive subset (the first 3.8M tokens of the download)
  covers 193 pairs, so the selected set covers 6.7× more distinct localizations for the same tokens.
- Coverage by family (pairs covered / found in all 10,000): Kv 612/1,822 · Kir 248/812 · KCa 246/839 · K2P 154/492 · KCNE 34/105.
- 234 of the 244 are primary research papers.

## Time and cost per stage

Savant cost at SubQ list prices ($0.10 per 1M input tokens, $0.50 per 1M output tokens; reasoning counts as output).
Savant was free on this day, so nothing was charged.

| Stage | Wall time | What happened | Savant cost (list) |
|---|---|---|---|
| Search (Europe PMC) | 18 min | 47,005 candidate papers | none |
| Download (PMC OA, 10 in parallel) | 53 min | 10,000 PDFs, 44 GB | none |
| Text extraction (PyMuPDF, 10 processes) | 21 min | 167,347 pages → 215M tokens | none |
| Savant reading (screening) | ~6 h (5 h 23 min + 38 min re-reading 584 skipped papers) | 606 requests of ~20 papers / ~430k tokens, 260 s each on average; 221.8M input tokens, 12.0M output tokens (8.9M of them reasoning) | $28.11 |
| Savant term normalization (2 passes) | ~1 h | 3,942 raw location terms → 2,535 atlas terms (~15 requests) | ~$0.25 |
| Selection (greedy max coverage) | < 1 s | 244 papers chosen | none |
| Copy chosen PDFs | ~2 min | 244 PDFs, 1 GB | none |
| One request over the 244 papers, as the app runs it | 14.7 min (883 s): 9.6 min reasoning before the first answer character, then 5.1 min writing | 3.66M input tokens → 115 localizations (92 quotes verbatim), 7 contradictions | $0.40 |
| **Total** | **≈ 8.5 h, unattended** | 10,000 papers triaged and the best 244 mapped | **≈ $29** |

Notes:
- Speed limit: SubQ allows 10 requests and 5M input tokens in flight per key. Reading ran 8 to 12 requests at a time, and
  12 caused about an hour of 429 retries; at a steady 8 to 10 in flight it would take about 4.5 h.
- The question matters: the first single request, asked only "potassium channels", returned 6 localizations in 364 s.
  Asking for "every family... every localization reported in every paper" returned 115.
- A person reading 10,000 papers at 30 min each would need about 5,000 h.

## Files

`03_kchannels/screen/`: `papers.json` (pages and tokens per paper), `batches/` (Savant's per-paper localization lists
with quote and page), `normalize.json`, `atlas_terms.json`, `selection.json`.
`05_kchannels_best/`: `manifest.json` (per paper: tokens, pages, precision, new pairs, one-line summary), `selection.json`
(covered and uncovered pairs), `results_single_request.json`, `single_request_timing.json`, `pdfs/`.
Tools: `D:\savant_pdf_tests\tools\k2p_screen.py --topic kchannels` and `tools\one_request.py`.

## Test: one full-context request per channel family (2026-12-13, afternoon)

Each request read all 244 papers (3.66M Savant tokens, the whole window) and asked for one family only. They ran one at a
time because SubQ caps input tokens in flight at 5M. Details: `family_runs_summary.md`, `results_by_family_merged.json`.

| | One request, all families | 5 requests, one family each |
|---|---|---|
| Localizations (findings) | 115 | 247 (merged, deduplicated) |
| Papers cited | 112 | 144 |
| Quotes found verbatim | 92 | 214 |
| Subunits per finding / places per finding | 2.6 / 4.9 (bundled) | 1.0 / 3.1 (precise) |
| Reference pairs matched (loose match) | 279 of 1,294 | 194 of 1,294 |
| Time | 14.7 min | 85.6 min sequential (+23.5 min for a failed Kir try that returned 1 finding and was repeated) |
| Cost (list) | $0.40 | $2.04 for 6 requests incl. the failed one |

Reading: splitting by family doubles the findings and makes each one precise (one subunit, verbatim quote), but every
request still stops at ~30 to 70 findings, so the total stays far below the ~1,294 pairs these papers contain. The single
request "matches" more pairs only because it bundles 2 to 3 subunits and ~5 places into each finding. Prompt caching
worked once (the Kir retry reused 3.66M cached tokens).
