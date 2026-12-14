# BodyProt benchmark: K2P subcellular-localization corpus (2026-12-12)

## Corpus
- 300 open-access papers about K2P channels (KCNK family: TREK-1/2, TRAAK, TASK-1/2/3, TWIK-1/2, THIK-1/2, TALK, TRESK). Found with Europe PMC, with a K2P term in the title or abstract. Ranked by a subcellular-localization relevance score, then the top 300 with a PDF in the PMC Open Access dataset were kept. 24 are reviews, and 4 candidates failed to download.
- Files: the benchmark corpus (PDFs, 1.2 GB, plus its manifest and parse cache) is kept outside this repository; the 214-paper demo subset is listed in `demo/k2p/manifest.json`.
- Size: **300 papers = 5.64M tokens**, about 19k tokens per paper. Savant's window is 4M, so **about 200 papers (3.79M) is the most one request can take**.

## 1. Local pipeline scaling (offline)
| papers | tokens | fits 4M | RAG window share of corpus | papers in RAG window | quote validation (app code), 2 quotes/paper |
|---|---|---|---|---|---|
| 25 | 0.44M | yes | 7.0% | 10 | 3.6 s |
| 50 | 0.92M | yes | 3.4% | 11 | 16 s |
| 100 | 1.83M | yes | 1.7% | 14 | 78 s |
| 200 | 3.79M | yes | 0.8% | 15 | 325 s |
| 300 | 5.64M | **no** | 0.55% | 15 | **782 s** |

Log-log slope against tokens: tokenizing 0.71 and TF-IDF retrieval 0.64 (both linear or better). **Quote validation has a slope of 2.1, which is quadratic.** `validate.quote_in_corpus` re-normalizes the whole corpus once for every finding.
A fix (normalize once, then use a 6-word shingle hash index) took the same 600 quotes from **782 s down to 2.2 s**, with identical hits (600/600).

## 2. Live Savant runs (subq-savant-1.4, effort high, app prompt and schema)
Each run is a single streamed request. Latency is wall-clock time.

| run | papers | prompt tokens | latency | output tokens (reasoning) | findings | subcellular | citation precision¹ | exact page | papers cited (coverage) | contradictions (cross-paper²) | RAG recall³ |
|---|---|---|---|---|---|---|---|---|---|---|---|
| app, max_tokens 32k | 25 | 420k | 439 s | 32,000 (32,000) **cut off** | **0** | 0 | – | – | 0 | 0 | – |
| app, 128k | 25 | 420k | 499 s | 33,301 (17,583) | 48 | 18 | 0.73 | 34 | 23 (92%) | 5 (0) | 12.5% |
| app, 128k | 100 | 1.77M | 641 s | 43,010 (24,612) | 67 | 34 | 0.78 | 49 | 50 (50%) | 7 (4) | 0% |
| app, 128k | 200 | 3.65M | 688 s | 50,257 (28,663) | 61 | 30 | 0.80 | 44 | 42 (21%) | 6 (3) | 1.6% |
| coverage prompt⁴, 128k | 25 | 420k | 373 s | 27,363 | 37 | 25 | 0.87 | 32 | 25 (100%) | 4 (1) | 13.5% |
| coverage prompt, 128k | 100 | 1.77M | 628 s | 57,941 | 94 | 85 | 0.82 | 73 | 94 (94%) | 2 (0) | 3.2% |
| coverage prompt, 128k | 200 | 3.65M | 700 s | 46,399 | 69 | 37 | 0.78 | 50 | 69 (35%) | 3 (3) | 2.9% |

¹ The quote appears verbatim in the paper whose DOI the finding cites.
² The contradiction's quotes come from 2 or more different papers.
³ The share of the full-context findings whose quote is inside the app's 32k-token TF-IDF RAG window. RAG got **0 cross-paper contradictions in every run**.
⁴ The app prompt plus a "go paper by paper, at least one finding per paper" instruction (`--exhaustive`).

### What this shows
- **Latency is strongly sublinear in context.** Going from 0.42M to 3.65M prompt tokens (8.7×) raised latency only from 499 s to 688 s (1.4×), a log-log slope of about 0.15 to 0.3. Output and reasoning dominate, and prefill over millions of tokens is nearly flat.
- **Long context beats RAG where it counts.** At 100 to 200 papers, the 32k RAG window holds 0.8 to 1.7% of the corpus and recovers 0 to 3% of the findings. Savant found cross-paper contradictions in one pass, such as TWIK-1/TREK-1 as the astrocyte passive conductance, and RAG found none.
- **The output budget is the bottleneck, not the context.** Findings level off at about 60 to 95 per request (about 45 to 60k output tokens). Paper coverage therefore falls from 92 to 100% at 25 papers to 21 to 35% at 200 papers.