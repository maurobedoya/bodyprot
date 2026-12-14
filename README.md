# BodyProt

**Long-context protein localization atlas powered by SubQ Savant.**

[![Download BodyProt](https://img.shields.io/github/v/release/maurobedoya/bodyprot?label=Download&style=for-the-badge)](https://github.com/maurobedoya/bodyprot/releases/latest)

**[⬇ Download BodyProt for Windows, macOS or Linux](https://github.com/maurobedoya/bodyprot/releases/latest)**: get the installer for your system from the latest release (`.exe` for Windows, `.dmg` for macOS, AppImage for Linux), install it and open BodyProt. No Python, Node or terminal needed. Older versions are on the [Releases page](https://github.com/maurobedoya/bodyprot/releases).

<!-- VIDEO: on github.com, edit this README and drag docs/media/bodyprot_demo.mp4 onto this line. GitHub replaces it with a link that plays here. -->

[▶ Watch the 1-minute demo video](docs/media/bodyprot_demo.mp4)

A researcher drops in a collection of scientific papers. In a **single** long-context request, [SubQ Savant](https://docs.subq.ai/) (`subq-savant-1.4`) reads them together and extracts where a protein family is found across organ → tissue → cell → subcellular compartment, with species, detection method, and an exact quote + page citation for every claim. Savant also reconciles consensus, contradictions, and gaps. Results are explored on an interactive 3D body atlas, protein cards (properties + PDB/AlphaFold), and a corpus chat.

Built for the Subquadratic [Contextmaxxing Competition](https://subq.ai/contextmax/rules).

## Why long context (not RAG)

Cross-paper reconciliation is the point:

> TREK-1 in DRG neurons: supported by papers A, C, F (IHC); contradicted by D (no signal in rat); only mRNA in human.

Chunk retrieval never sees A and D in the same window, so contradictions disappear. BodyProt therefore:

1. Sends the **full corpus** in one Savant request (paper count + token count shown in the UI).
2. Keeps the corpus as an **identical prompt prefix** + `prompt_cache_key` for cheap follow-up chat.
3. Was benchmarked against a **RAG baseline** (same schema on top-k ~32k-token chunks): see [Benchmark results](#benchmark-results). `POST /api/compare` still recomputes it.

## Architecture

```text
PDFs → PyMuPDF (+ [[DOI|page]] markers) → token estimate
        ↓
  SubQ Savant 1.4 (structured JSON schema, one request)
        ↓
  quote validation → SQLite/JSON → React UI
        ↳ atlas heatmap → cell view → protein / Mol* / chat
        ↳ RAG baseline comparison (API only; results below)
```

## Getting started

Open BodyProt and follow the three steps on the home screen:

1. **Try a demo** — pick demo 1 (potassium channels) or demo 2 (K2P channels) and click **View map**: it opens the cached Savant run (`demo/<id>/results.json`) at once, no PDFs or API key needed.
2. **Download papers** (optional) — fetches that demo's open-access PDFs listed in `demo/<id>/manifest.json` from PubMed Central (progress bar in the UI). Needed for evidence pages, Ask and live runs.
3. **Add API key** (optional) — needed for live extraction, Ask, and your own PDFs.

### SubQ API key

Click the key pill (top right) or "Add API key". The app shows how to get one:

1. Sign up / sign in at [console.subq.ai](https://console.subq.ai).
2. Create a key on the [API keys](https://console.subq.ai/api-keys) page.
3. Add credit under [Billing](https://console.subq.ai/billing) (Savant is pay-as-you-go, per token).
4. Paste it in BodyProt and click **Verify & save**.

The key stays in the browser (localStorage, or sessionStorage if "remember" is off) and is sent to the local backend as the `X-SubQ-Key` header; it is never written to disk. Alternatively, put `SUBQ_API_KEY` in `.env` (`cp .env.example .env`); a browser key takes priority.

| Variable | Purpose |
|----------|---------|
| `SUBQ_API_KEY` | Optional server-side key ([console.subq.ai](https://console.subq.ai)) |
| `SUBQ_MODEL` | default `subq-savant-1.4` |
| `PROMPT_CACHE_KEY` | stable cache key for corpus chats |

Never commit `.env`.

## Demo corpora (open access only)

Two analyzed demos ship with the app. PDFs are **not** in git; each demo's manifest has the PMC Open Access link of every paper.

| Demo | Folder | Papers | Pages | Tokens (est.) | Bundled map |
|------|--------|--------|-------|---------------|-------------|
| 1. Potassium channels | `demo/k_channels` | 244 | 3,174 | ~3.8M | 150 localizations of 70 proteins from a BodyProt agent run: one Savant read of all 244 papers for every protein, then 6 review reads of the whole corpus for the proteins it missed, answers merged and deduplicated (124 quotes found word for word) |
| 2. K2P channels | `demo/k2p` | 214 | 2,998 | ~3.8M | 653 localizations from per-paper screening plus one long-context request (consensus, contradictions, gaps) |

Demo 1 is the best non-redundant set picked by Savant from 10,000 open-access potassium-channel papers (see `demo/k_channels/SELECTION.md`); demo 2 the same for every open-access K2P paper found (2,507 screened). Both fit Savant's 4M-token window in one request.

```text
demo/<id>/
  manifest.json       # in git: DOI, PMCID, title, license, PMC OA pdf_url, default flag, order (1 = demo 1)
  corpus_dois.txt     # in git
  results.json        # in git: the cached Savant run that "View map" opens
  selection.json      # in git: how the papers were chosen
  comparison.json     # in git (K2P only): long context vs RAG metrics
  pdfs/               # gitignored — downloaded by the app / make demo-pdfs
  cache/              # gitignored — parsed text with [[DOI|page]] markers
```

A new demo is a new folder with these files; the app lists every `demo/*/manifest.json`, sorted by `order`.

## Benchmark results

Measured on K2P-channel corpora with `subq-savant-1.4` (effort high, the app's prompt and schema). Full reports: [`docs/BENCHMARK_K2P.md`](docs/BENCHMARK_K2P.md), [`demo/k2p/BENCHMARK.md`](demo/k2p/BENCHMARK.md) and [`demo/k2p/comparison.json`](demo/k2p/comparison.json).

### K2P demo: one long-context request vs RAG

214 papers, 3,795,109 tokens, one Savant request, compared with the same extraction over a ~32k-token TF-IDF retrieval window.

| Metric | Full corpus (one request) | RAG (~32k tokens) |
|---|---:|---:|
| Prompt tokens | 3,795,109 | 31,740 |
| Localizations found | **81** | 38 |
| Distinct papers cited (DOIs) | **54** | 12 |
| Quotes verified in the corpus | **70** | 35 |
| Contradictions reported | 4 | 5 |
| Citation accuracy | 86.4% | 92.1% |

RAG's citations are slightly more precise because it only sees 12 papers; it misses most of the corpus. Against a reference of 580 (channel, location) pairs with own-data evidence, found by per-paper screening, the single request recovers 65 (11%): the output budget, not the context window, limits one request. The K2P demo map therefore combines per-paper screening (653 findings) with the long-context request's reconciliation.

### Scaling with corpus size (300-paper K2P corpus)

Each run is a single streamed request; latency is wall-clock from the client.

| Papers | Prompt tokens | Latency | Findings | Citation precision¹ | Papers cited | Cross-paper contradictions | RAG recall² |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 25 | 420k | 499 s | 48 | 0.73 | 23 (92%) | 0 | 12.5% |
| 100 | 1.77M | 641 s | 67 | 0.78 | 50 (50%) | 4 | 0% |
| 200 | 3.65M | 688 s | 61 | 0.80 | 42 (21%) | 3 | 1.6% |
| 100, "paper by paper" prompt | 1.77M | 628 s | 94 | 0.82 | 94 (94%) | 0 | 3.2% |
| 200, "paper by paper" prompt | 3.65M | 700 s | 69 | 0.78 | 69 (35%) | 3 | 2.9% |

¹ The quote appears verbatim in the paper whose DOI the finding cites. ² Share of the full-context findings whose quote falls inside the app's 32k-token RAG window; RAG found **0 cross-paper contradictions in every run**.

**What it shows**

- **Latency is strongly sublinear in context**: 8.7× more prompt tokens (0.42M → 3.65M) cost only 1.4× more time (499 s → 688 s). Output and reasoning dominate; prefill over millions of tokens is nearly flat.
- **Long context beats RAG where it matters**: at 100–200 papers the 32k window holds 0.8–1.7% of the corpus and recovers 0–3% of the findings, and it never sees two papers that disagree.
- **Output is the bottleneck**: findings level off at ~60–95 per request, so paper coverage falls as the corpus grows. That is why the app splits very large corpora into batches and why the K2P demo uses per-paper screening for breadth.


Local pipeline (offline) at 300 papers / 5.64M tokens: tokenizing and TF-IDF retrieval scale linearly or better (log-log slopes 0.71 and 0.64). 300 papers do not fit Savant's 4M window; ~200 papers (3.79M tokens) is the most one request takes.

## API surface

- `GET /api/demo/list` · `GET /api/demo/status?id=` · `POST /api/demo/download` `{demo, subset}` (background job, poll status)
- `POST /api/corpus/upload` · `POST /api/corpus/demo` `{demo}` (409 until that demo's PDFs are downloaded)
- `POST /api/settings/verify-key` (uses `X-SubQ-Key` header or `.env`)
- `POST /api/extract` · `GET /api/results/{id}` · CSV/JSON/HTML export
- `POST /api/compare` (long context vs RAG metrics) · `POST /api/chat`
- `GET /api/structures/{gene_or_uniprot}`
- `GET /api/library` and `/api/library/...` (saved runs and folders) · `GET /api/terms/suggest` · `POST /api/terms/resolve` (protein and family names)
- `GET /api/usage` · `DELETE /api/usage` (tokens per Savant request from SubQ's `usage` field, cost estimated from the list prices in `backend/app/config.py`)

## Tests

```bash
make test
```

Covers PDF page markers, schema, and UniProt/PDB/AlphaFold lookups.

## More docs

- Benchmark: [Benchmark results](#benchmark-results) · [`demo/k2p/comparison.json`](demo/k2p/comparison.json)

## Credits & licenses

- Code: MIT (see [`LICENSE`](LICENSE))
- SubQ Savant via OpenAI-compatible API
- Anatomy: Human Reference Atlas 3D Reference Organ Sets, united male v1.8 and united female v1.5 (HuBMAP, CC BY 4.0), simplified; see [`frontend/public/models/ATTRIBUTION.md`](frontend/public/models/ATTRIBUTION.md)
- Female body surface: Blender Studio Human Base Meshes v1.4.1, realistic female (CC0)
- Mouse: "Lab Mouse" by Just8 on Sketchfab (CC BY 4.0) as the body surface; chest and belly organs from the micro-CT organ segmentations of Rosenhain et al., Scientific Data 2018 (CC0); brain, eyes and glands from the Digimouse whole-body atlas (Dogdas et al. 2007, USC), CC BY-SA 4.0
- Cell view: procedural three.js model (no third-party asset)
- Structures: UniProt, RCSB PDB, AlphaFold DB
- Literature: open-access papers found with Europe PMC and downloaded from the PubMed Central Open Access dataset; respect each paper’s license in the manifest

## Limitations

- Large corpora (1–3M tokens) need a valid SubQ key, patience, and rate-limit backoff.
- Ontology mapping (UBERON/CL/GO) is best-effort from model output.
- Mol* full bundle is optional; PDB ids also open via RCSB 3D view.
