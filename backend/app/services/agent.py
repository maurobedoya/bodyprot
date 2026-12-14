"""BodyProt's mapping agent: several full-context Savant reads, planned, checked and merged.

Why: one Savant request reads the whole corpus (up to ~4M tokens) but can only *write* about 80-100
localizations with their quotes before its answer is cut. A family like K+ channels has far more than
that in 250 papers, so one request returns a small sample. The agent spends more requests, each one
over the FULL corpus, each asking about fewer proteins, so the total is no longer capped by one answer.

Loop
1. Scout (local tool, free): count, per protein, how many papers mention any of its names.
2. Plan (Savant, short call over the scout table only): group proteins into requests so each request's
   expected localizations fit one answer; split very frequent proteins by organ system. A deterministic
   planner checks the plan and replaces it if it misses proteins or exceeds the request budget.
3. Extract (Savant, full corpus each time, corpus first so the prefix can be cached): one request per
   group, a few at a time.
4. Review: an answer that was cut is split and asked again; a protein the scout saw in several papers
   that got no localization gets a second, focused look. One extra round, within the request budget.
5. Merge, deduplicate, check every quote against the PDFs' text, then reconcile (one short Savant call
   over the merged findings).
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from app.config import get_settings
from app.models.schema import EXTRACTION_JSON_SCHEMA, CorpusState, ExtractionResult, Finding
from app.services import batching, usage
from app.services.extract import SYSTEM_PROMPT
from app.services.subq import Cancelled, SubQClient
from app.services.terms import Member, TermSet
from app.services.uploads import BREAK, SAFE_TOKENS, WINDOW_TOKENS
from app.services.validate import validate_findings

logger = logging.getLogger(__name__)

BUDGET = 80  # localizations one answer holds comfortably (quotes included) before max_tokens cuts it
PER_PAPER = 0.8  # expected localizations per paper naming a protein (K2P demo: 653 over 861 protein-paper pairs)
MAX_FOLLOWUPS = 8  # extra reads the review may add, over all review rounds
REVIEW_ROUNDS = 2  # round 2 re-asks cut/empty answers; round 3 splits a round-2 read that failed again
ANSWER_CAP = 100  # findings asked for at most in one answer, so it ends before max_tokens
FOLLOWUP_GROUP = 4  # proteins per follow-up read

FOCI: dict[str, str] = {
    "all": "",
    "nervous": "the nervous system only (brain, spinal cord, retina, peripheral and sensory ganglia, nerves, glia)",
    "outside_nervous": "every organ, tissue and cell OUTSIDE the nervous system only (heart, vessels, lung, kidney, gut, glands, immune, reproductive, cell lines...)",
    "cardio_renal": "the heart, blood vessels, lungs, kidney, adrenal and the other endocrine glands only",
    "other": "every organ and tissue that is NOT the nervous system, heart, vessels, lung, kidney, adrenal or another endocrine gland (gut, liver, pancreas, skin, muscle, bone, immune, reproductive, cell lines...)",
}
SPLITS = {2: ["nervous", "outside_nervous"], 3: ["nervous", "cardio_renal", "other"]}


# --------------------------------------------------------------------------- 1. scout


def _pattern(name: str) -> re.Pattern | None:
    """A regex for one name as papers write it: TREK-1 / TREK1 / TREK 1, Kcnk3 = KCNK3, TASK not TASK-3."""
    name = name.strip()
    if len(name) < 3:
        return None
    if " " in name or len(name) > 14:  # descriptive name: case-insensitive, flexible spaces
        body = r"\s+".join(re.escape(w) for w in name.split())
        return re.compile(r"(?<![\w-])" + body + r"(?![\w-])", re.I)
    core = re.sub(r"[\s\-_]", "", name)
    parts = re.findall(r"[A-Za-z]+|\d+|[^A-Za-z\d]+", core)
    body = ""
    for i, p in enumerate(parts):
        if i and (p[0].isdigit() != parts[i - 1][-1].isdigit()) and p[0].isalnum() and parts[i - 1][-1].isalnum():
            body += r"[-\s]?"
        body += re.escape(p)
    if any(c.isdigit() for c in core):
        return re.compile(r"(?<![\w-])" + body + r"(?![\w]|\.\d)", re.I)
    # letters only (TRAAK, TASK): exact case, and not the start of a numbered name (TASK-3)
    return re.compile(r"(?<![\w-])" + body + r"(?![\w]|[-\s]?\d)")


def scout(members: list[Member], papers: list[tuple[Any, str]]) -> dict[str, dict]:
    """Per protein: papers that mention it, total mentions, and the name seen most."""
    # cheap prefilter: a name can only match where its letters and digits appear back to back
    pats = {m.symbol: [(s, p, re.sub(r"[\W_]", "", s.lower())) for s in m.synonyms if (p := _pattern(s))] for m in members}
    stats = {m.symbol: {"papers": 0, "mentions": 0, "names": defaultdict(int), "dois": []} for m in members}
    for paper, text in papers:
        compact = re.sub(r"[\W_]", "", text.lower())
        for m in members:
            n = 0
            for s, p, key in pats[m.symbol]:
                if not key or key not in compact:
                    continue
                k = sum(1 for _ in p.finditer(text))
                if k:
                    stats[m.symbol]["names"][s] += k
                    n += k
            if n:
                stats[m.symbol]["papers"] += 1
                stats[m.symbol]["mentions"] += n
                doi = getattr(paper, "doi", "") or ""
                if doi:
                    stats[m.symbol]["dois"].append((n, doi))
    for st in stats.values():
        names = sorted(st["names"].items(), key=lambda kv: -kv[1])
        st["names"] = [k for k, _ in names[:3]]
        st["dois"] = [d for _, d in sorted(st["dois"], key=lambda x: -x[0])]
    return stats


def expected(st: dict) -> int:
    return math.ceil(st["papers"] * PER_PAPER) if st["papers"] else 0


# --------------------------------------------------------------------------- 2. plan


def _req(members: list[str], focus: str = "all", title: str = "", why: str = "") -> dict:
    return {"members": members, "focus": focus, "title": title, "why": why}


def plan_rule_based(members: list[Member], stats: dict[str, dict], max_requests: int, per_protein: bool = False) -> list[dict]:
    """First-fit-decreasing: heavy proteins alone (split by organ system if above one answer), the rest
    packed together, members of the same subfamily first, never more than max_requests."""
    seen = [m for m in members if stats[m.symbol]["papers"] > 0]
    seen.sort(key=lambda m: -expected(stats[m.symbol]))
    reqs: list[dict] = []
    bins: list[dict] = []
    for m in seen:
        e = expected(stats[m.symbol])
        if e > BUDGET:
            k = 3 if e > 2 * BUDGET else 2
            for f in SPLITS[k]:
                reqs.append(_req([m.symbol], f) | {"_exp": e / k, "_group": m.group})
            continue
        if per_protein:
            reqs.append(_req([m.symbol]) | {"_exp": e, "_group": m.group})
            continue
        fit = [b for b in bins if b["_exp"] + e <= BUDGET]
        fit.sort(key=lambda b: (b["_group"] != m.group, -b["_exp"]))
        if fit:
            fit[0]["members"].append(m.symbol)
            fit[0]["_exp"] += e
        else:
            bins.append(_req([m.symbol]) | {"_exp": e, "_group": m.group})
    reqs += bins
    # over budget: first undo organ-system splits, then merge the two lightest requests
    while len(reqs) > max_requests:
        split = [r for r in reqs if r["focus"] != "all"]
        if split:
            sym = split[-1]["members"][0]
            parts = [r for r in reqs if r["focus"] != "all" and r["members"] == [sym]]
            reqs = [r for r in reqs if r not in parts] + [_req([sym]) | {"_exp": sum(p["_exp"] for p in parts), "_group": parts[0]["_group"]}]
            continue
        reqs.sort(key=lambda r: r["_exp"])
        a, b = reqs[0], reqs[1]
        reqs = reqs[2:] + [_req(a["members"] + b["members"]) | {"_exp": a["_exp"] + b["_exp"], "_group": a["_group"]}]
    return reqs


PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["requests", "summary"],
    "properties": {
        "summary": {"type": "string"},
        "requests": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "members", "focus", "why"],
                "properties": {
                    "title": {"type": "string"},
                    "members": {"type": "array", "items": {"type": "string"}},
                    "focus": {"type": "string", "enum": list(FOCI)},
                    "why": {"type": "string"},
                },
            },
        },
    },
}


def plan_with_savant(
    terms: TermSet, members: list[Member], stats: dict[str, dict], max_requests: int, client: SubQClient,
    papers: int, cancel=None, on_progress=None,
) -> tuple[list[dict], str]:
    rows = [
        f"{m.symbol} | {m.display} | {m.group or '-'} | {stats[m.symbol]['papers']} | {stats[m.symbol]['mentions']} | ~{expected(stats[m.symbol])}"
        for m in members if stats[m.symbol]["papers"] > 0
    ]
    focus_lines = "\n".join(f'- "{k}": {v or "no restriction"}' for k, v in FOCI.items())
    messages = [
        {"role": "system", "content": "You are the planning step of BodyProt, an agent that maps where proteins are localized in a corpus of scientific papers using several full-corpus reads by a long-context model."},
        {"role": "user", "content": (
            f"Study: {terms.label}. Corpus: {papers} papers.\n"
            f"Each extraction request reads the WHOLE corpus but its answer holds at most about {BUDGET} localizations "
            "(each with a quote); beyond that the answer is cut and localizations are lost.\n"
            f"Plan at most {max_requests} requests that together cover every protein below. Rules:\n"
            f"- Keep each request's expected localizations (sum of the last column) under {BUDGET}.\n"
            "- A protein expected above the budget gets its own requests split by organ-system focus "
            "(nervous + outside_nervous, or nervous + cardio_renal + other); otherwise focus is \"all\".\n"
            "- Put proteins of the same subfamily, or that papers usually study together, in the same request.\n"
            "- Use only the gene symbols in the first column; every protein must appear in at least one request.\n"
            "- Fewer requests is better when the budget allows.\n\n"
            f"Focus options:\n{focus_lines}\n\n"
            "Scout table (gene | everyday name | subfamily | papers mentioning it | mentions | expected localizations):\n"
            + "\n".join(rows)
        )},
    ]
    raw = client.structured_json(
        messages, PLAN_SCHEMA, schema_name="bodyprot_agent_plan", reasoning_effort="low", max_tokens=16000,
        on_progress=on_progress, cancel=cancel,
    )
    return raw.get("requests", []), raw.get("summary", "")


def check_plan(plan: list[dict], members: list[Member], stats: dict[str, dict], max_requests: int) -> tuple[list[dict], list[str]]:
    """Keep Savant's plan if it is sound; fix small gaps; otherwise fall back to the rule-based plan."""
    known = {m.symbol for m in members if stats[m.symbol]["papers"] > 0}
    issues: list[str] = []
    out: list[dict] = []
    for r in plan:
        mem = [s for s in dict.fromkeys(r.get("members") or []) if s in known]
        if not mem:
            continue
        focus = r.get("focus") if r.get("focus") in FOCI else "all"
        out.append(_req(mem, focus, (r.get("title") or "")[:80], (r.get("why") or "")[:240]))
    covered = {s for r in out for s in r["members"]}
    missing = sorted(known - covered)
    if missing:
        issues.append(f"the plan left out {', '.join(missing)}")
        extra = plan_rule_based([m for m in members if m.symbol in missing], stats, max(1, max_requests - len(out)))
        out += [_req(r["members"], r["focus"], why="added by the plan check") for r in extra]
    heavy = [r for r in out if sum(expected(stats[s]) for s in r["members"]) / (1 if r["focus"] == "all" else 2) > BUDGET * 1.6]
    if heavy:
        issues.append(f"{len(heavy)} request(s) expected far above one answer")
    if len(out) > max_requests or heavy or not out:
        issues.append("used the rule-based plan instead")
        return plan_rule_based(members, stats, max_requests), issues
    return out, issues


# --------------------------------------------------------------------------- 3. extract


def _member_lines(ms: list[Member]) -> str:
    lines = []
    for m in ms:
        names = ", ".join(s for s in m.synonyms if s != m.symbol)[:400]
        lines.append(f"- {m.display} (gene {m.symbol}{', UniProt ' + m.uniprot if m.uniprot else ''}): also written {names or m.symbol}")
    return "\n".join(lines)


def build_messages(corpus_text: str, terms: TermSet, ms: list[Member], focus: str, hints: dict[str, list[str]] | None = None) -> list[dict]:
    """Corpus first and identical in every request, so SubQ can reuse the cached prefix; the task last.
    `hints`: for a follow-up read, the papers (DOIs) where the scout saw each protein named."""
    if ms:
        scope = (
            "THIS REQUEST covers ONLY these proteins (other requests cover the rest of the study):\n"
            f"{_member_lines(ms)}\n"
            "Ignore every other protein, including other members of the same family.\n"
            "For protein.name use the first name given (e.g. the everyday name), for protein.gene the gene symbol, "
            "for protein.uniprot the accession given, for protein.family the study name.\n"
        )
    else:
        scope = f"Proteins of interest: {terms.label}.\n"
    where = FOCI.get(focus) or ""
    if where:
        scope += f"Report localizations in {where}. Another request covers the other organs.\n"
    if hints:
        by = {m.symbol: m.display for m in ms}
        scope += "Where to look first (papers in which each protein is named; search the rest of the corpus too):\n" + "\n".join(
            f"- {by.get(sym, sym)}: {', '.join(dois[:12])}" for sym, dois in hints.items() if dois
        ) + "\n"
    task = (
        f"TASK. Study: {terms.label}.\n{scope}"
        "Be exhaustive within this scope: report every distinct localization (organ, tissue, cell type, subcellular) "
        "of these proteins in every paper of the corpus, one finding per paper and localization, with species, "
        "evidence type and expression level. Keep each quote short (one sentence, under 200 characters), exact, from the paper.\n"
        f"Write at most {ANSWER_CAP} findings; if there are more, keep distinct localizations and proteins first. Never repeat a "
        "finding or a sentence. A protein with no localization in the corpus is simply left out: few or no findings is a valid answer.\n"
        "List properties (conductance, selectivity, gating, disease) only for these proteins, briefly. "
        "Leave all three reconciliation lists empty: a final step reconciles every request together."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"===== CORPUS START =====\n{corpus_text}\n===== CORPUS END =====\n\n{task}"},
    ]


def _canon(findings: list[Finding], ms: list[Member], terms: TermSet) -> list[Finding]:
    """File every finding under its member's gene symbol and everyday name (TREK1, Kcnk2 -> TREK-1 / KCNK2)."""
    if not ms:
        return findings
    by = {}
    for m in ms:
        for s in [m.symbol, m.display, *m.synonyms]:
            by[re.sub(r"[\W_]", "", s.lower())] = m
    out = []
    for f in findings:
        m = by.get(re.sub(r"[\W_]", "", (f.protein.gene or "").lower())) or by.get(re.sub(r"[\W_]", "", (f.protein.name or "").lower()))
        if m is None and len(ms) == 1:
            m = ms[0]
        if m is None:
            continue  # a protein outside this request: another request owns it
        f.protein.name, f.protein.gene = m.display or m.symbol, m.symbol
        f.protein.uniprot = f.protein.uniprot or m.uniprot
        f.protein.family = terms.label
        out.append(f)
    return out


# --------------------------------------------------------------------------- the run


class AgentRun:
    """State shared with the progress UI (job["agent"])."""

    def __init__(self, emit: Callable[[dict], None]) -> None:
        self.emit = emit
        self.lock = threading.Lock()
        self.log: list[dict] = []
        self.requests: list[dict] = []
        self.stage = "scouting"
        self.scout: list[dict] = []

    def say(self, text: str, kind: str = "info") -> None:
        with self.lock:
            self.log.append({"t": time.time(), "text": text, "kind": kind})
        self.push()

    def set_stage(self, stage: str) -> None:
        self.stage = stage
        self.push()

    def view(self) -> dict:
        with self.lock:
            return {
                "stage": self.stage,
                "log": list(self.log[-60:]),
                "requests": [{k: v for k, v in r.items() if not k.startswith("_")} for r in self.requests],
                "scout": self.scout,
            }

    def push(self, **extra: Any) -> None:
        self.emit({"agent": self.view(), **extra})


def run_agent(
    corpus: CorpusState,
    terms: TermSet,
    *,
    client: SubQClient,
    strategy: str = "auto",  # auto | per_protein | single
    max_requests: int = 12,
    concurrency: int = 3,
    review: bool = True,  # re-ask cut/failed reads and proteins that came back empty
    on_progress: Callable[[dict], None] | None = None,
    cancel: threading.Event | None = None,
) -> ExtractionResult:
    settings = get_settings()
    emit = on_progress or (lambda p: None)
    st = AgentRun(emit)
    sink = usage.current_sink()
    members = [m for m in terms.members if m.enabled]
    max_requests = max(1, min(int(max_requests or 10), 40))

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise Cancelled()

    # ---- corpus slices: the whole corpus, or windows of it when it is bigger than one request
    papers = batching.paper_texts(corpus)
    if corpus.token_count > WINDOW_TOKENS - 50_000:
        slices = [BREAK.join(t for _, t, _ in b) for b in batching.plan(corpus)]
        st.say(f"The corpus ({corpus.token_count/1e6:.1f}M tokens) is bigger than one Savant window: every request runs over "
               f"{len(slices)} windows of up to {SAFE_TOKENS/1e6:.1f}M tokens.", "warn")
    else:
        slices = [BREAK.join(t for _, t in papers)]
    full_text = BREAK.join(t for _, t in papers)

    # ---- 1. scout
    st.set_stage("scouting")
    emit({"phase": "scouting"})
    if members:
        st.say(f"Scouting {len(papers)} papers for {len(members)} proteins and {sum(len(m.synonyms) for m in members)} names…")
        stats = scout(members, papers)
        seen = [m for m in members if stats[m.symbol]["papers"]]
        unseen = [m for m in members if not stats[m.symbol]["papers"]]
        st.scout = sorted(
            ({"symbol": m.symbol, "display": m.display, "group": m.group, "papers": stats[m.symbol]["papers"],
              "mentions": stats[m.symbol]["mentions"], "names": stats[m.symbol]["names"]} for m in members),
            key=lambda r: -r["papers"],
        )
        st.say(f"{len(seen)} of {len(members)} proteins are named in the papers"
               + (f"; skipping {len(unseen)} never mentioned ({', '.join(m.display for m in unseen[:8])}{'…' if len(unseen) > 8 else ''})." if unseen else "."))
        if seen:
            top = sorted(seen, key=lambda m: -stats[m.symbol]["papers"])[:4]
            st.say("Most studied: " + ", ".join(f"{m.display} ({stats[m.symbol]['papers']} papers)" for m in top) + ".")
    else:
        stats, seen = {}, []
        st.say(f"No gene list for “{terms.label}”: one request with the text as typed.")
    check()

    # ---- 2. plan
    st.set_stage("planning")
    emit({"phase": "planning"})
    if not seen:
        plan = [_req([m.symbol for m in members]) ] if members else [_req([])]
        if members:
            st.say("The scout found none of the names; one request asks Savant about all of them anyway.", "warn")
    elif strategy == "single":
        plan = [_req([m.symbol for m in seen], title="All proteins")]
        st.say("Strategy: one request for every protein (you chose this under Advanced options).")
    elif strategy == "per_protein":
        plan = plan_rule_based(seen, stats, max_requests, per_protein=True)
        st.say(f"Strategy: one request per protein → {len(plan)} requests.")
    else:
        total = sum(expected(stats[m.symbol]) for m in seen)
        if total <= BUDGET:
            plan = [_req([m.symbol for m in seen], title="All proteins", why=f"~{total} localizations expected: one answer holds them")]
            st.say(f"About {total} localizations expected: one full read is enough.")
        else:
            st.say(f"About {total} localizations expected, more than one answer holds (~{BUDGET}). Asking Savant to plan the reads…")
            try:
                proposed, summary = plan_with_savant(terms, seen, stats, max_requests, client, len(papers), cancel=cancel,
                                                     on_progress=lambda p: emit({k: v for k, v in p.items() if k in ("reasoning_chars", "output_chars")}))
                plan, issues = check_plan(proposed, seen, stats, max_requests)
                if summary:
                    st.say("Savant's plan: " + summary[:400])
                for i in issues:
                    st.say("Plan check: " + i, "warn")
            except Cancelled:
                raise
            except Exception as exc:
                logger.exception("agent planning failed")
                plan = plan_rule_based(seen, stats, max_requests)
                st.say(f"Planning call failed ({exc}); using the rule-based plan.", "warn")
    by_sym = {m.symbol: m for m in members}
    for i, r in enumerate(plan):
        ms = [by_sym[s] for s in r["members"] if s in by_sym]
        title = r.get("title") or (", ".join(m.display for m in ms[:4]) + (f" +{len(ms) - 4}" if len(ms) > 4 else "") if ms else terms.label)
        if r["focus"] != "all":
            title += f" · {r['focus'].replace('_', ' ')}"
        exp = sum(expected(stats[m.symbol]) for m in ms) if stats else 0
        st.requests.append({
            "id": i + 1, "title": title, "members": [m.symbol for m in ms], "focus": r["focus"], "why": r.get("why", ""),
            "expected": round(exp / (1 if r["focus"] == "all" else len(SPLITS.get(2)))) if exp else None,
            "status": "queued", "findings": 0, "output_chars": 0, "reasoning_chars": 0, "started": None, "finished": None,
            "note": "", "round": 1,
        })
    st.say(f"Plan: {len(st.requests)} full-corpus request{'s' if len(st.requests) > 1 else ''}"
           + (f" × {len(slices)} windows" if len(slices) > 1 else "") + f", {min(concurrency, len(st.requests))} at a time.")
    check()

    # ---- 3. extract
    results: dict[int, list[ExtractionResult]] = defaultdict(list)

    def run_one(req: dict) -> None:
        with usage.use_sink(sink):
            check()
            ms = [by_sym[s] for s in req["members"]]
            def started(req=req) -> None:  # Savant has capacity for it: it is being sent now
                with st.lock:
                    if req["status"] != "running":
                        req.update(status="running", started=time.time())
                st.push()

            with st.lock:
                req.update(status="waiting")
            st.push()
            got: list[ExtractionResult] = []
            cut: str | bool = False
            for si, text in enumerate(slices):
                def prog(p: dict, req=req) -> None:
                    with st.lock:
                        req["output_chars"] = p.get("output_chars", req["output_chars"])
                        req["reasoning_chars"] = p.get("reasoning_chars", req["reasoning_chars"])
                    st.push()
                hints = {m.symbol: stats[m.symbol]["dois"] for m in ms if m.symbol in stats} if req["round"] > 1 else None
                try:
                    raw = client.structured_json(
                        build_messages(text, terms, ms, req["focus"], hints), EXTRACTION_JSON_SCHEMA,
                        schema_name="bodyprot_extraction", reasoning_effort=settings.reasoning_effort_extract,
                        prompt_cache_key=f"bodyprot-{corpus.corpus_id}-{si}",
                        # a small follow-up never needs the full budget; a runaway answer stops sooner
                        max_tokens=128000 if len(ms) > FOLLOWUP_GROUP or req["round"] == 1 else 72000,
                        on_progress=prog, cancel=cancel, on_start=started,
                    )
                except RuntimeError as exc:  # cut before one complete finding: keep going, the review splits it
                    if "incomplete JSON" not in str(exc):
                        raise
                    m_ = re.search(r"finish_reason=(\w+)", str(exc))
                    raw = {"findings": [], "properties": [], "_truncated": m_.group(1) if m_ else "incomplete"}
                r = ExtractionResult(protein_group=terms.label, findings=raw.get("findings", []), properties=raw.get("properties", []),
                                     paper_count=len(corpus.papers), token_count=corpus.token_count, model=settings.subq_model)
                r.findings = _canon(r.findings, ms, terms)
                if raw.get("_truncated"):
                    cut = raw["_truncated"]
                got.append(r)
            n = sum(len(r.findings) for r in got)
            why = ("Savant started repeating itself, so the answer was stopped" if cut == "repetition"
                   else "the answer ran out of space")
            with st.lock:
                req.update(status="cut" if cut else "done", finished=time.time(), findings=n,
                           note=f"{why} after {n} complete localizations" if cut else "")
                results[req["id"]] = got
            st.say(f"Read {req['id']} ({req['title']}): {n} localizations"
                   + (f" ({why}{'; the review will retry it' if review else ''})" if cut else "") + ".",
                   "warn" if cut else "info")

    def warm_up() -> None:
        """Load the corpus into SubQ's prompt cache with one short pass, so every read after it (all of them
        in parallel) pays the cached input rate (~10%) instead of each one starting cold."""
        st.say(f"Loading the corpus into Savant's cache with one short pass, so the {len(st.requests)} reads that follow "
               "pay the cached rate…")
        t0 = time.time()

        def one(si_text: tuple[int, str]) -> dict:
            si, text = si_text
            with usage.use_sink(sink):
                return client.warm_cache(build_messages(text, terms, [], "all")[:1] + [
                    {"role": "user", "content": f"===== CORPUS START =====\n{text}\n===== CORPUS END =====\n\nReply with the single word OK."}
                ], prompt_cache_key=f"bodyprot-{corpus.corpus_id}-{si}", cancel=cancel)

        try:
            with ThreadPoolExecutor(max_workers=len(slices)) as pool:
                rows = list(pool.map(one, enumerate(slices)))
            cached = sum(r.get("cached_tokens", 0) for r in rows)
            note = " (it was already warm)" if cached > 0.5 * sum(r.get("prompt_tokens", 0) for r in rows) else ""
            st.say(f"Cache ready in {time.time() - t0:.0f} s{note}.")
        except Cancelled:
            raise
        except Exception as exc:  # not essential: the reads still work, just at the full input rate
            logger.exception("cache warm-up failed")
            st.say(f"Cache warm-up failed ({str(exc)[:120]}); the reads start anyway.", "warn")

    def run_all(reqs: list[dict]) -> None:
        errors: list[str] = []

        def safe(req: dict) -> None:
            try:
                run_one(req)
            except Cancelled:
                with st.lock:
                    req.update(status="cancelled", finished=time.time())
            except Exception as exc:
                logger.exception("agent request %s failed", req["id"])
                with st.lock:
                    req.update(status="failed", finished=time.time(), note=str(exc)[:200])
                errors.append(str(exc))
                st.say(f"Read {req['id']} failed ({str(exc)[:160]}){'; the review will retry it' if review else ''}.", "warn")
            finally:
                done = sum(1 for r in st.requests if r["status"] in ("done", "cut", "failed"))
                st.push(batches_done=done, findings_so_far=sum(r["findings"] for r in st.requests))

        with ThreadPoolExecutor(max_workers=max(1, min(concurrency, len(reqs)))) as pool:
            list(pool.map(safe, reqs))
        check()

    st.set_stage("extracting")
    emit({"phase": "extracting", "batches": len(st.requests), "batches_done": 0})
    if len(st.requests) > 1:
        warm_up()
    run_all(list(st.requests))

    # ---- 4. review: re-ask what was cut, failed or came back empty, in smaller groups
    extra_left = MAX_FOLLOWUPS

    def add_reads(follow: list[dict], rnd: int) -> list[dict]:
        base = len(st.requests)
        out = []
        for i, r in enumerate(follow):
            ms = [by_sym[s] for s in r["members"]]
            title = ", ".join(m.display for m in ms[:4]) + (f" +{len(ms) - 4}" if len(ms) > 4 else "")
            if r["focus"] != "all":
                title += f" · {r['focus'].replace('_', ' ')}"
            req = {"id": base + i + 1, "title": title, "members": r["members"], "focus": r["focus"], "why": r["why"],
                   "expected": None, "status": "queued", "findings": 0, "output_chars": 0, "reasoning_chars": 0,
                   "started": None, "finished": None, "note": "", "round": rnd}
            st.requests.append(req)
            out.append(req)
        return out

    def split(r: dict, reason: str) -> list[dict]:
        """A read to redo, smaller: groups of a few proteins, or one protein by organ system."""
        if len(r["members"]) > 1:
            k = max(2, math.ceil(len(r["members"]) / FOLLOWUP_GROUP)) if r["round"] > 1 else 2
            size = math.ceil(len(r["members"]) / k)
            return [_req(r["members"][i:i + size], r["focus"], why=f"read {r['id']} {reason}; asking again with fewer proteins")
                    for i in range(0, len(r["members"]), size)]
        if r["focus"] == "all":
            return [_req(r["members"], f, why=f"read {r['id']} {reason}; splitting it by organ system") for f in SPLITS[2]]
        return [_req(r["members"], r["focus"], why=f"read {r['id']} {reason}; one more try")] if r["round"] == 1 else []

    pending = list(st.requests)
    if not review:
        st.say("Review is off (Advanced options): the map uses the planned reads only.")
    for rnd in range(2, 2 + REVIEW_ROUNDS) if review else ():
        check()
        st.set_stage("reviewing")
        emit({"phase": "reviewing"})
        follow: list[dict] = []
        free: list[dict] = []  # reads refused because SubQ was busy: same read again, outside the budget
        for r in pending:
            if r["status"] == "failed" and ("429" in r["note"] or "concurrent input tokens" in r["note"].lower()):
                free.append(_req(r["members"], r["focus"], why=f"read {r['id']} was refused while SubQ was busy; same read again"))
            elif r["status"] == "cut" and r["findings"] == 0:
                follow += split(r, "stopped before a complete localization")
            elif r["status"] == "cut":
                follow += split(r, "was cut")
            elif r["status"] == "failed":
                follow += split(r, "failed")
        if rnd == 2 and stats:  # proteins the scout saw in several papers that got nothing back
            got_by: dict[str, int] = defaultdict(int)
            for rs in results.values():
                for res in rs:
                    for f in res.findings:
                        got_by[f.protein.gene] += 1
            retried = {s for r in follow for s in r["members"]}
            missed = [m for m in seen if not got_by.get(m.symbol) and stats[m.symbol]["papers"] >= 3 and m.symbol not in retried]
            missed.sort(key=lambda m: -stats[m.symbol]["papers"])
            if missed:
                st.say("Review: " + ", ".join(f"{m.display} ({stats[m.symbol]['papers']} papers)" for m in missed[:6])
                       + (f" and {len(missed) - 6} more" if len(missed) > 6 else "")
                       + " got no localization; asking again in small groups, pointing Savant at the papers that name them.", "warn")
                for i in range(0, len(missed), FOLLOWUP_GROUP):
                    follow.append(_req([m.symbol for m in missed[i:i + FOLLOWUP_GROUP]],
                                       why="named in several papers but no localization came back: a focused second look"))
        if len(follow) > extra_left:
            st.say(f"Review: {len(follow) - extra_left} more follow-up read(s) would help but the review budget is used up.", "warn")
            follow = follow[:extra_left]
        follow = free + follow
        if not follow:
            if rnd == 2:
                st.say("Review: every answer was complete and every frequently named protein has localizations.")
            break
        extra_left -= len(follow) - len(free)
        st.say(f"Review: {len(follow)} follow-up read{'s' if len(follow) > 1 else ''}.")
        pending = add_reads(follow, rnd)
        st.set_stage("extracting")
        emit({"phase": "extracting", "batches": len(st.requests)})
        run_all(pending)

    # ---- 5. merge, verify, reconcile
    all_results = [r for rid in sorted(results) for r in results[rid]]
    if not all_results:
        raise RuntimeError("Every Savant request failed. " + "; ".join(r["note"] for r in st.requests if r["note"])[:400])
    st.set_stage("merging")
    emit({"phase": "verifying"})
    merged = batching.merge(all_results, terms.label, len(corpus.papers), corpus.token_count)
    before = sum(len(r.findings) for r in all_results)
    merged = validate_findings(merged, full_text)
    verified = sum(1 for f in merged.findings if f.quote_verified)
    st.say(f"Merged {before} localizations from {len(all_results)} answers: {len(merged.findings)} after removing duplicates, "
           f"{verified} with the quote found word for word in the PDFs.")
    # only problems that no later read recovered are worth showing on the map
    recovered = {s for r in st.requests if r["status"] == "done" for s in r["members"]}
    merged.notes = [
        f"Read {r['id']} ({r['title']}): {r['note']}" for r in st.requests
        if r["note"] and r["status"] in ("cut", "failed") and not set(r["members"]) <= recovered
    ]
    if len(merged.findings) > 1:
        st.set_stage("reconciling")
        emit({"phase": "reconciling", "output_chars": 0, "reasoning_chars": 0})
        try:
            merged.reconciliation = batching.reconcile(merged, client, cancel=cancel)
            st.say(f"Reconciled: {len(merged.reconciliation.consensus)} consensus points, "
                   f"{len(merged.reconciliation.contradictions)} contradictions, {len(merged.reconciliation.gaps)} gaps.")
        except Cancelled:
            raise
        except Exception as exc:
            logger.exception("agent reconcile failed")
            merged.notes.append(f"The final reconciliation failed ({exc}).")
    st.set_stage("done")
    merged.agent = {"terms": terms.model_dump(), "strategy": strategy, "review": review, **st.view()}
    return merged


__all__ = ["run_agent", "scout", "plan_rule_based", "check_plan", "build_messages", "FOCI", "BUDGET"]
