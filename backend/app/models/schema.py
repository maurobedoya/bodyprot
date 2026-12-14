from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


ExpressionLevel = Literal["high", "moderate", "low", "absent", "not stated"]
EvidenceType = Literal[
    "protein (IHC/WB/IF)",
    "mRNA (ISH/qPCR/RNA-seq)",
    "functional (electrophysiology)",
    "other",
]


class ProteinRef(BaseModel):
    name: str
    gene: str = ""
    uniprot: str = ""
    family: str = ""


class SourceRef(BaseModel):
    doi: str = ""
    title: str = ""
    year: int | None = None
    page: int | None = None


class Finding(BaseModel):
    protein: ProteinRef
    species: str = ""
    organ: str = ""
    tissue: str = ""
    cell_type: str = ""
    subcellular: str = ""
    evidence_type: str = "other"
    expression_level: str = "not stated"
    quote: str
    source: SourceRef
    uberon: str = ""
    cl: str = ""
    go_cc: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    quote_verified: bool = False


class CitedValue(BaseModel):
    value: str
    quote: str = ""
    source: SourceRef = Field(default_factory=SourceRef)


class ProteinProperties(BaseModel):
    protein: ProteinRef
    unitary_conductance: CitedValue | None = None
    ion_selectivity: CitedValue | None = None
    gating_modulators: list[CitedValue] = Field(default_factory=list)
    disease_associations: list[CitedValue] = Field(default_factory=list)


class ConsensusItem(BaseModel):
    description: str
    supporting_papers: int = 0
    dois: list[str] = Field(default_factory=list)


class ContradictionItem(BaseModel):
    description: str
    quotes: list[str] = Field(default_factory=list)
    dois: list[str] = Field(default_factory=list)


class GapItem(BaseModel):
    description: str


class Reconciliation(BaseModel):
    consensus: list[ConsensusItem] = Field(default_factory=list)
    contradictions: list[ContradictionItem] = Field(default_factory=list)
    gaps: list[GapItem] = Field(default_factory=list)


class ExtractionResult(BaseModel):
    protein_group: str
    findings: list[Finding] = Field(default_factory=list)
    properties: list[ProteinProperties] = Field(default_factory=list)
    reconciliation: Reconciliation = Field(default_factory=Reconciliation)
    paper_count: int = 0
    token_count: int = 0
    model: str = "subq-savant-1.4"
    cached: bool = False
    cached_label: str | None = None
    run_id: str | None = None
    mode: Literal["full_corpus", "rag_baseline"] = "full_corpus"
    notes: list[str] = Field(default_factory=list)  # problems worth showing (cut answers, skipped batches)
    agent: dict[str, Any] | None = None  # the mapping agent's trace: terms, scout table, plan, requests, log


class CorpusPaper(BaseModel):
    doi: str = ""
    title: str = ""
    year: int | None = None
    path: str = ""
    page_count: int = 0
    char_count: int = 0
    license: str = ""
    tokens: int = 0  # estimated tokens of this paper's text (0 = unknown)


class CorpusState(BaseModel):
    corpus_id: str
    papers: list[CorpusPaper] = Field(default_factory=list)
    token_count: int = 0
    text_path: str = ""
    source: str = "upload"


class ComparisonResult(BaseModel):
    protein_group: str
    full_corpus: dict[str, Any]
    rag_baseline: dict[str, Any]
    metrics: dict[str, Any]
    chart: dict[str, Any]


# Strict JSON schema for Savant structured outputs (additionalProperties false).
EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings", "properties", "reconciliation"],
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "protein",
                    "species",
                    "organ",
                    "tissue",
                    "cell_type",
                    "subcellular",
                    "evidence_type",
                    "expression_level",
                    "quote",
                    "source",
                    "uberon",
                    "cl",
                    "go_cc",
                    "confidence",
                ],
                "properties": {
                    "protein": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name", "gene", "uniprot", "family"],
                        "properties": {
                            "name": {"type": "string"},
                            "gene": {"type": "string"},
                            "uniprot": {"type": "string"},
                            "family": {"type": "string"},
                        },
                    },
                    "species": {"type": "string"},
                    "organ": {"type": "string"},
                    "tissue": {"type": "string"},
                    "cell_type": {"type": "string"},
                    "subcellular": {"type": "string"},
                    "evidence_type": {"type": "string"},
                    "expression_level": {"type": "string"},
                    "quote": {"type": "string"},
                    "source": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["doi", "title", "year", "page"],
                        "properties": {
                            "doi": {"type": "string"},
                            "title": {"type": "string"},
                            "year": {"type": "integer"},
                            "page": {"type": "integer"},
                        },
                    },
                    "uberon": {"type": "string"},
                    "cl": {"type": "string"},
                    "go_cc": {"type": "string"},
                    "confidence": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                    },
                },
            },
        },
        "properties": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "protein",
                    "unitary_conductance",
                    "ion_selectivity",
                    "gating_modulators",
                    "disease_associations",
                ],
                "properties": {
                    "protein": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name", "gene", "uniprot", "family"],
                        "properties": {
                            "name": {"type": "string"},
                            "gene": {"type": "string"},
                            "uniprot": {"type": "string"},
                            "family": {"type": "string"},
                        },
                    },
                    "unitary_conductance": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["value", "quote", "source"],
                        "properties": {
                            "value": {"type": "string"},
                            "quote": {"type": "string"},
                            "source": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["doi", "title", "year", "page"],
                                "properties": {
                                    "doi": {"type": "string"},
                                    "title": {"type": "string"},
                                    "year": {"type": "integer"},
                                    "page": {"type": "integer"},
                                },
                            },
                        },
                    },
                    "ion_selectivity": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["value", "quote", "source"],
                        "properties": {
                            "value": {"type": "string"},
                            "quote": {"type": "string"},
                            "source": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["doi", "title", "year", "page"],
                                "properties": {
                                    "doi": {"type": "string"},
                                    "title": {"type": "string"},
                                    "year": {"type": "integer"},
                                    "page": {"type": "integer"},
                                },
                            },
                        },
                    },
                    "gating_modulators": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["value", "quote", "source"],
                            "properties": {
                                "value": {"type": "string"},
                                "quote": {"type": "string"},
                                "source": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "required": ["doi", "title", "year", "page"],
                                    "properties": {
                                        "doi": {"type": "string"},
                                        "title": {"type": "string"},
                                        "year": {"type": "integer"},
                                        "page": {"type": "integer"},
                                    },
                                },
                            },
                        },
                    },
                    "disease_associations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["value", "quote", "source"],
                            "properties": {
                                "value": {"type": "string"},
                                "quote": {"type": "string"},
                                "source": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "required": ["doi", "title", "year", "page"],
                                    "properties": {
                                        "doi": {"type": "string"},
                                        "title": {"type": "string"},
                                        "year": {"type": "integer"},
                                        "page": {"type": "integer"},
                                    },
                                },
                            },
                        },
                    },
                },
            },
        },
        "reconciliation": {
            "type": "object",
            "additionalProperties": False,
            "required": ["consensus", "contradictions", "gaps"],
            "properties": {
                "consensus": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["description", "supporting_papers", "dois"],
                        "properties": {
                            "description": {"type": "string"},
                            "supporting_papers": {"type": "integer"},
                            "dois": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "contradictions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["description", "quotes", "dois"],
                        "properties": {
                            "description": {"type": "string"},
                            "quotes": {"type": "array", "items": {"type": "string"}},
                            "dois": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "gaps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["description"],
                        "properties": {"description": {"type": "string"}},
                    },
                },
            },
        },
    },
}
