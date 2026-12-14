"""Turn what the user types into the exact proteins to look for, with every name they go by.

Sources
- HGNC (genenames.org): approved human gene symbols, aliases, previous symbols and the gene-group
  hierarchy (e.g. "Potassium channels" -> voltage-gated, inwardly rectifying, two-pore...). Four
  public files, downloaded once into data/refdata (about 19 MB) and searched locally, so typing is
  instant and works offline afterwards.
- UniProt (rest.uniprot.org): protein names, short names and accessions of human Swiss-Prot entries,
  and a free-text fallback for names HGNC does not know ("angiotensin converting enzyme 2").

`suggest(q)` feeds the search box; `resolve(q, pick)` returns a TermSet: the members to map (one for a
protein, all genes of a family) with their synonyms, which the user can edit under Advanced options.
"""
from __future__ import annotations

import bisect
import csv
import logging
import re
import threading
from collections import defaultdict
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings

logger = logging.getLogger(__name__)

HGNC_BASE = "https://storage.googleapis.com/public-download-files/hgnc"
HGNC_FILES = {
    "hgnc_complete_set.txt": f"{HGNC_BASE}/tsv/tsv/hgnc_complete_set.txt",
    "family.csv": f"{HGNC_BASE}/csv/csv/genefamily_db_tables/family.csv",
    "hierarchy.csv": f"{HGNC_BASE}/csv/csv/genefamily_db_tables/hierarchy.csv",
    "gene_has_family.csv": f"{HGNC_BASE}/csv/csv/genefamily_db_tables/gene_has_family.csv",
}
UNIPROT = "https://rest.uniprot.org/uniprotkb/search"
MAX_ENRICH = 400  # members enriched with UniProt names (bigger families keep HGNC names only)


# --------------------------------------------------------------------------- models


class Member(BaseModel):
    symbol: str  # HGNC symbol: findings are filed under it (protein.gene)
    display: str = ""  # the name papers use most (TREK-1), shown on the map (protein.name)
    name: str = ""
    uniprot: str = ""
    synonyms: list[str] = Field(default_factory=list)  # every name searched for, symbol included
    group: str = ""  # subfamily shown in Advanced options
    enabled: bool = True


class TermSet(BaseModel):
    query: str
    label: str
    kind: Literal["protein", "family", "custom"] = "custom"
    source: str = ""
    members: list[Member] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class Suggestion(BaseModel):
    kind: Literal["protein", "family"]
    id: str  # "gene:KCNK2" | "family:277"
    label: str
    detail: str = ""
    count: int = 1


# --------------------------------------------------------------------------- HGNC index


def _norm(s: str) -> str:
    """Key for symbol-like names: case, hyphens, spaces and dots ignored (TREK-1 == trek1)."""
    return re.sub(r"[\s\-_./()+]", "", s.lower())


_SPLIT = re.compile(r"[a-z0-9]+")
_STOP = {"and", "the", "of", "family", "families", "subfamily", "protein", "proteins", "gene", "genes", "containing", "domain"}
# shorthand people type -> words HGNC uses in group names
_EXPAND = {
    "k": "potassium", "k+": "potassium", "na": "sodium", "na+": "sodium", "ca": "calcium", "ca2+": "calcium",
    "cl": "chloride", "cl-": "chloride", "k2p": "potassium two pore", "kv": "potassium voltage gated",
    "kir": "potassium inwardly rectifying", "nav": "sodium voltage gated", "cav": "calcium voltage gated",
    "trp": "transient receptor potential", "gpcr": "g protein coupled receptors", "gpcrs": "g protein coupled receptors",
    "slc": "solute carriers", "abc": "atp binding cassette", "ion": "", "2p": "two pore", "twopore": "two pore",
    "map": "mitogen activated protein", "mapk": "mitogen activated protein kinase",
}


def _words(s: str) -> list[str]:
    s = s.lower().replace("-", " ")
    out: list[str] = []
    for raw in re.findall(r"[a-z0-9+\-]+", s):
        exp = _EXPAND.get(raw)
        for w in (exp.split() if exp is not None else _SPLIT.findall(raw)):
            if w in _STOP:
                continue
            out.append(_stem(w))
    return list(dict.fromkeys(out))


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


class _Gene:
    __slots__ = ("hgnc_id", "symbol", "name", "aliases", "prev", "uniprot", "families")

    def __init__(self, hgnc_id: str, symbol: str, name: str, aliases: list[str], prev: list[str], uniprot: str):
        self.hgnc_id = hgnc_id
        self.symbol = symbol
        self.name = name
        self.aliases = aliases
        self.prev = prev
        self.uniprot = uniprot
        self.families: list[int] = []


class _Index:
    def __init__(self, root: Path) -> None:
        self.genes: dict[str, _Gene] = {}  # symbol -> gene
        self.by_id: dict[str, _Gene] = {}
        self.keys: dict[str, set[str]] = defaultdict(set)  # normalized name -> symbols
        self.sorted_keys: list[str] = []
        self.fam_name: dict[int, str] = {}
        self.fam_abbr: dict[int, str] = {}
        self.fam_words: dict[int, list[str]] = {}
        self.fam_len: dict[int, int] = {}
        self.children: dict[int, list[int]] = defaultdict(list)
        self.parents: dict[int, list[int]] = defaultdict(list)
        self.fam_genes: dict[int, set[str]] = defaultdict(set)
        self._load(root)

    def _load(self, root: Path) -> None:
        with (root / "hgnc_complete_set.txt").open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if row.get("status") != "Approved" or row.get("locus_group") != "protein-coding gene":
                    continue
                split = lambda v: [x.strip() for x in (v or "").strip('"').split("|") if x.strip()]  # noqa: E731
                g = _Gene(row["hgnc_id"].split(":")[-1], row["symbol"], row["name"], split(row.get("alias_symbol")),
                          split(row.get("prev_symbol")), (split(row.get("uniprot_ids")) or [""])[0])
                self.genes[g.symbol] = g
                self.by_id[g.hgnc_id] = g
                for k in [g.symbol, *g.aliases, *g.prev]:
                    if len(k) >= 2:
                        self.keys[_norm(k)].add(g.symbol)
        self.sorted_keys = sorted(self.keys)
        with (root / "family.csv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                fid = int(row["id"])
                self.fam_name[fid] = row["name"].strip()
                abbr = (row.get("abbreviation") or "").strip()
                self.fam_abbr[fid] = "" if abbr == "NULL" else abbr
                self.fam_len[fid] = len(re.findall(r"[a-z0-9]+", row["name"].lower()))
                self.fam_words[fid] = list(dict.fromkeys(_words(row["name"]) + ([abbr.lower()] if abbr and abbr != "NULL" else [])))
        with (root / "hierarchy.csv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                p, c = int(row["parent_fam_id"]), int(row["child_fam_id"])
                self.children[p].append(c)
                self.parents[c].append(p)
        with (root / "gene_has_family.csv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                g = self.by_id.get(row["hgnc_id"])
                if g:
                    fid = int(row["family_id"])
                    g.families.append(fid)
                    self.fam_genes[fid].add(g.symbol)

    # -- families
    def descendants(self, fid: int) -> list[int]:
        out, stack, seen = [], [fid], set()
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            out.append(x)
            stack.extend(self.children.get(x, []))
        return out

    def family_members(self, fid: int) -> list[tuple[str, str]]:
        """(symbol, subgroup label) for every gene in the family and its subfamilies."""
        out: dict[str, str] = {}
        direct = self.children.get(fid, [])
        for sym in self.fam_genes.get(fid, ()):
            out.setdefault(sym, self.fam_name[fid])
        for child in direct:
            label = self.fam_name.get(child, "")
            for d in self.descendants(child):
                for sym in self.fam_genes.get(d, ()):
                    out.setdefault(sym, label)
        return sorted(out.items(), key=lambda kv: (kv[1], _natural(kv[0])))

    def family_size(self, fid: int) -> int:
        return len({s for d in self.descendants(fid) for s in self.fam_genes.get(d, ())})

    def search_families(self, q: str, limit: int = 6) -> list[tuple[float, int]]:
        qw = _words(q)
        partial = not q.endswith(" ")
        if not qw:
            return []
        qn = _norm(q)
        scored: list[tuple[float, int]] = []
        for fid, words in self.fam_words.items():
            if self.fam_abbr.get(fid) and _norm(self.fam_abbr[fid]) == qn:
                scored.append((2.0, fid))
                continue
            # while typing, the last word may be unfinished ("potassium ch")
            hit = sum(
                1 for i, w in enumerate(qw)
                if any(x == w or ((len(w) >= 3 or (i == len(qw) - 1 and partial)) and x.startswith(w)) for x in words)
            )
            if hit < len(qw):
                continue
            # complete coverage; prefer names with few extra words and big families
            extra = max(len(words) - len(qw), 0)
            raw_extra = max(self.fam_len.get(fid, len(words)) - len(re.findall(r"[a-z0-9]+", q.lower())), 0)
            size = self.family_size(fid)
            if not size:
                continue
            scored.append((1.0 + 1.0 / (1 + extra) + 0.05 / (1 + raw_extra) + min(size, 500) / 5000, fid))
        scored.sort(reverse=True)
        return scored[:limit]

    # -- genes
    def search_genes(self, q: str, limit: int = 8) -> list[str]:
        qn = _norm(q)
        if not qn:
            return []
        exact = sorted(self.keys.get(qn, ()), key=lambda s: (s != q.upper(), s))
        out = list(exact)
        i = bisect.bisect_left(self.sorted_keys, qn)
        while i < len(self.sorted_keys) and len(out) < limit * 3 and self.sorted_keys[i].startswith(qn):
            for s in sorted(self.keys[self.sorted_keys[i]], key=_natural):
                if s not in out:
                    out.append(s)
            i += 1
        # the official symbol first among prefix hits (KCNK1, KCNK2... before aliases)
        head, tail = out[: len(exact)], out[len(exact):]
        tail.sort(key=lambda s: (not _norm(s).startswith(qn), _natural(s)))
        return (head + tail)[:limit]


def _natural(s: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s))


_INDEX: _Index | None = None
_INDEX_LOCK = threading.Lock()


def refdata_dir() -> Path:
    d = get_settings().data_dir / "refdata"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_refdata() -> Path:
    root = refdata_dir()
    for name, url in HGNC_FILES.items():
        path = root / name
        if path.exists() and path.stat().st_size > 1000:
            continue
        logger.info("downloading %s", url)
        with httpx.stream("GET", url, timeout=120.0, follow_redirects=True) as r:
            r.raise_for_status()
            tmp = path.with_suffix(".part")
            with tmp.open("wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
        tmp.replace(path)
    return root


def index() -> _Index:
    global _INDEX
    with _INDEX_LOCK:
        if _INDEX is None:
            _INDEX = _Index(ensure_refdata())
        return _INDEX


def status() -> dict:
    root = refdata_dir()
    have = all((root / n).exists() for n in HGNC_FILES)
    return {"ready": _INDEX is not None, "downloaded": have}


# --------------------------------------------------------------------------- UniProt

_UNIPROT_CACHE: dict[str, dict] = {}
_SHORT = re.compile(r"(?<![\w(])([A-Z][A-Za-z]{0,6}[A-Z][\w]*(?:-?\d[\w.]*)?|[A-Z]{1,5}-?\d+[A-Za-z]?(?:\.\d+)?)(?![\w)])")


def _uniprot_entry(e: dict) -> dict:
    desc = e.get("proteinDescription") or {}
    full, short = [], []

    def take(n: dict | None) -> None:
        if not n:
            return
        if (n.get("fullName") or {}).get("value"):
            full.append(n["fullName"]["value"])
        short.extend(s["value"] for s in n.get("shortNames") or [] if s.get("value"))

    take(desc.get("recommendedName"))
    for n in desc.get("alternativeNames") or []:
        take(n)
    gene = ""
    for g in e.get("genes") or []:
        if (g.get("geneName") or {}).get("value"):
            gene = g["geneName"]["value"]
            break
    # short names buried in alternative full names ("... channel protein TREK-1")
    for name in full[1:]:
        for m in _SHORT.findall(re.sub(r"\b[\w-]+-(related|like|associated)\b", " ", name)):
            if any(c.isdigit() for c in m) or (m.isupper() and len(m) >= 4):
                short.append(m)
    return {"accession": e.get("primaryAccession", ""), "gene": gene, "full": full, "short": short}


def uniprot_enrich(symbols: list[str]) -> dict[str, dict]:
    """UniProt names for human Swiss-Prot entries of these gene symbols (cached; failures ignored)."""
    need = [s for s in symbols if s not in _UNIPROT_CACHE]
    for i in range(0, len(need), 80):
        chunk = need[i : i + 80]
        q = "(" + " OR ".join(f"gene_exact:{s}" for s in chunk) + ") AND organism_id:9606 AND reviewed:true"
        try:
            r = httpx.get(UNIPROT, params={"query": q, "fields": "accession,gene_primary,protein_name", "format": "json", "size": 500}, timeout=25.0)
            r.raise_for_status()
            for e in r.json().get("results", []):
                ent = _uniprot_entry(e)
                if ent["gene"] and ent["gene"] not in _UNIPROT_CACHE:
                    _UNIPROT_CACHE[ent["gene"]] = ent
        except Exception as exc:  # UniProt is a bonus: HGNC names still work
            logger.warning("UniProt lookup failed: %s", exc)
            break
        for s in chunk:
            _UNIPROT_CACHE.setdefault(s, {})
    return {s: _UNIPROT_CACHE.get(s) or {} for s in symbols}


def uniprot_search(q: str, limit: int = 5) -> list[dict]:
    """Free-text UniProt search (human, reviewed) for names HGNC does not index."""
    try:
        r = httpx.get(
            UNIPROT,
            params={"query": f"({q}) AND organism_id:9606 AND reviewed:true", "fields": "accession,gene_primary,protein_name",
                    "format": "json", "size": limit},
            timeout=6.0,
        )
        r.raise_for_status()
        return [_uniprot_entry(e) for e in r.json().get("results", [])]
    except Exception as exc:
        logger.warning("UniProt search failed: %s", exc)
        return []


# --------------------------------------------------------------------------- public API


def _synonyms(g: _Gene, up: dict) -> list[str]:
    """Every name to search for. Leaves out names that are another gene's official symbol (KCNA5's
    old alias HK2 is hexokinase 2): they would pull in papers about a different protein."""
    genes = index().genes
    seen: set[str] = set()
    out: list[str] = []
    for s in [g.symbol, *(up.get("short") or []), *g.aliases, *g.prev, *(up.get("full") or [])[:3], g.name]:
        s = s.strip()
        k = s.lower()
        if len(s) < 3 or k in seen:
            continue
        if s != g.symbol and s.upper() in genes and s.upper() != g.symbol:
            continue
        seen.add(k)
        out.append(s)
    out[1:] = sorted(out[1:], key=lambda s: " " in s)  # short names first, descriptive names after
    return out


def _drop_ambiguous(members: list[Member]) -> None:
    """In a family, a bare stem like TASK or TWIK names the subfamily, not one member: drop it when another
    member is called stem+number (TASK-3, TWIK-1), so it does not inflate one member's counts."""
    numbered: dict[str, set[str]] = defaultdict(set)
    for m in members:
        for s in m.synonyms:
            mm = re.fullmatch(r"([A-Za-z]{2,6})[-\s]?\d+[A-Za-z]?", s)
            if mm:
                numbered[mm.group(1).lower()].add(m.symbol)
    owners: dict[str, set[str]] = defaultdict(set)
    for m in members:
        for s in m.synonyms:
            owners[_norm(s)].add(m.symbol)
    for m in members:
        m.synonyms = [
            s for s in m.synonyms
            if s == m.symbol
            or not ((s.isalpha() and len(s) <= 6 and numbered.get(s.lower(), set()) - {m.symbol}) or len(owners[_norm(s)]) > 1)
        ]


def member(symbol: str, group: str = "", up: dict | None = None) -> Member | None:
    idx = index()
    g = idx.genes.get(symbol)
    if not g:
        return None
    up = up if up is not None else uniprot_enrich([symbol]).get(symbol, {})
    syns = _synonyms(g, up)
    return Member(symbol=g.symbol, display=_display(g.symbol, syns, up.get("short")), name=g.name, uniprot=up.get("accession") or g.uniprot,
                  synonyms=syns, group=group)


_IUPHAR = re.compile(r"(?:[A-Z][a-z]{1,2}|KCa|KNa)\d{1,2}\.\d{1,2}")  # Kv1.3, Kir2.1, Nav1.7, KCa1.1
_NUMBERED = re.compile(r"[A-Z]{3,6}-\d{1,2}")  # TREK-1, TASK-3
_WORDLIKE = re.compile(r"[A-Z]{4,6}")  # TRAAK, TRESK


def _display(symbol: str, syns: list[str], up_short: list[str] | None = None) -> str:
    """A protein's everyday name when it has one (TREK-1, TRAAK, Kv1.3), else the gene symbol."""
    pool = [x for x in syns[1:] if " " not in x and not x.upper().startswith(symbol[:4].upper())]
    shorts = {x.lower() for x in (up_short or [])}
    words = {x.lower() for x in pool if _WORDLIKE.fullmatch(x)}
    for rule in (
        lambda x: _IUPHAR.fullmatch(x) and not x.upper().startswith("K2P"),
        # TREK-1, but TRESK rather than TRESK-2 when the bare name is used too
        lambda x: _NUMBERED.fullmatch(x) and x.lower() in shorts and x.split("-")[0].lower() not in words,
        lambda x: _WORDLIKE.fullmatch(x) and (x.lower() in shorts or any(n.lower().startswith(x.lower() + "-") for n in pool)),
        lambda x: _NUMBERED.fullmatch(x) and x.lower() in shorts,
        lambda x: _NUMBERED.fullmatch(x),
    ):
        for x in pool:
            if rule(x):
                return x
    return symbol


def suggest(q: str, limit: int = 8) -> list[Suggestion]:
    q = q.strip()
    if len(q) < 2:
        return []
    idx = index()
    out: list[Suggestion] = []
    for _, fid in idx.search_families(q, limit=4):
        n = idx.family_size(fid)
        abbr = idx.fam_abbr.get(fid)
        out.append(Suggestion(kind="family", id=f"family:{fid}", label=idx.fam_name[fid],
                              detail=f"{'Gene group ' + abbr + ' · ' if abbr else 'Gene group · '}{n} proteins", count=n))
    genes = idx.search_genes(q, limit=limit)
    if not genes and not out and len(q) >= 4:  # descriptive names: ask UniProt
        for e in uniprot_search(q, limit=5):
            if e["gene"] in idx.genes and e["gene"] not in genes:
                genes.append(e["gene"])
    for sym in genes[:limit]:
        g = idx.genes[sym]
        aka = [a for a in g.aliases[:3]]
        out.append(Suggestion(kind="protein", id=f"gene:{sym}", label=sym,
                              detail=g.name[:1].upper() + g.name[1:] + (f" · also {', '.join(aka)}" if aka else "")))
    # a strong exact gene hit goes first ("TREK-1" is a protein, not a group)
    if genes and _norm(q) in idx.keys and out and out[0].kind == "family":
        prot = [s for s in out if s.kind == "protein"]
        fam = [s for s in out if s.kind == "family"]
        out = prot[:1] + fam + prot[1:]
    return out[: limit + 4]


def resolve(q: str, pick: str | None = None) -> TermSet:
    """The proteins to map for a query. `pick` is a suggestion id the user chose ("gene:X", "family:N")."""
    q = q.strip()
    idx = index()
    if not pick:
        if idx.keys.get(_norm(q)):
            pick = f"gene:{sorted(idx.keys[_norm(q)], key=lambda s: (s != q.upper(), s))[0]}"
        else:
            fams = idx.search_families(q, limit=1)
            if fams and fams[0][0] >= 1.2:
                pick = f"family:{fams[0][1]}"
            else:
                hits = [e for e in uniprot_search(q, limit=3) if e["gene"] in idx.genes]
                if hits:
                    pick = f"gene:{hits[0]['gene']}"
    if pick and pick.startswith("gene:"):
        m = member(pick[5:])
        if m:
            return TermSet(query=q, label=m.symbol if _norm(q) == _norm(m.symbol) else q or m.symbol, kind="protein",
                           source=f"HGNC {m.symbol}" + (f" · UniProt {m.uniprot}" if m.uniprot else ""), members=[m])
    if pick and pick.startswith("family:"):
        fid = int(pick.split(":")[1])
        pairs = idx.family_members(fid)
        notes = []
        ups = uniprot_enrich([s for s, _ in pairs[:MAX_ENRICH]])
        if len(pairs) > MAX_ENRICH:
            notes.append(f"UniProt names were added to the first {MAX_ENRICH} of {len(pairs)} proteins; the rest use HGNC names.")
        members = [m for s, grp in pairs if (m := member(s, grp, ups.get(s, {})))]
        _drop_ambiguous(members)
        for m in members:  # the everyday name may have been an ambiguous stem (TWIK)
            if m.display not in m.synonyms:
                m.display = _display(m.symbol, m.synonyms, (ups.get(m.symbol) or {}).get("short"))
        abbr = idx.fam_abbr.get(fid)
        return TermSet(query=q, label=q or idx.fam_name[fid], kind="family",
                       source=f"HGNC gene group {idx.fam_name[fid]}" + (f" ({abbr})" if abbr else ""), members=members, notes=notes)
    return TermSet(query=q, label=q, kind="custom", source="", members=[],
                   notes=["No protein or gene group matched; Savant will search for the text as typed."])


def warm() -> None:
    """Load the index in the background at startup (downloads the HGNC files the first time)."""
    def _go() -> None:
        try:
            index()
        except Exception:
            logger.exception("could not load HGNC reference data")
    threading.Thread(target=_go, daemon=True).start()


__all__ = ["Member", "TermSet", "Suggestion", "suggest", "resolve", "member", "warm", "status"]
