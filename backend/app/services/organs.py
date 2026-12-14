from __future__ import annotations

import re
from collections import defaultdict

from app.models.schema import ExtractionResult, Finding

# Atlas organ ids used by the frontend low-poly body
ORGAN_ALIASES: dict[str, list[str]] = {
    "brain": ["brain", "cerebrum", "cerebellum", "cortex", "hippocampus", "hypothalamus", "thalamus", "striatum", "amygdala"],
    "spinal_cord": ["spinal cord", "spinal"],
    "drg": ["drg", "dorsal root", "peripheral nerve", "sensory neuron", "trigeminal"],
    "heart": ["heart", "cardiac", "atrium", "ventricle", "myocardium"],
    "lung": ["lung", "pulmonary", "airway", "alveolar"],
    "kidney": ["kidney", "renal", "nephron"],
    "liver": ["liver", "hepatic", "hepatocyte"],
    "pancreas": ["pancreas", "islet", "beta cell"],
    "gut": ["gut", "intestine", "colon", "stomach", "gi ", "enteric"],
    "muscle": ["muscle", "skeletal muscle", "myocyte"],
    "skin": ["skin", "keratinocyte", "dermis", "epidermis"],
    "adrenal": ["adrenal", "adrenal cortex", "adrenal medulla"],
    "retina": ["retina", "photoreceptor", "ocular"],
}


def map_organ(text: str) -> str | None:
    t = (text or "").lower()
    for organ_id, aliases in ORGAN_ALIASES.items():
        for alias in aliases:
            if alias in t:
                return organ_id
    return None


def organ_heatmap(result: ExtractionResult) -> dict[str, dict]:
    counts: dict[str, int] = defaultdict(int)
    proteins: dict[str, set[str]] = defaultdict(set)
    for finding in result.findings:
        organ = map_organ(finding.organ) or map_organ(finding.tissue) or map_organ(finding.cell_type)
        if not organ:
            continue
        counts[organ] += 1
        proteins[organ].add(finding.protein.name)
    return {
        organ: {
            "count": counts[organ],
            "proteins": sorted(proteins[organ]),
        }
        for organ in counts
    }


def findings_for_organ(result: ExtractionResult, organ_id: str) -> list[Finding]:
    out: list[Finding] = []
    for finding in result.findings:
        mapped = map_organ(finding.organ) or map_organ(finding.tissue) or map_organ(finding.cell_type)
        if mapped == organ_id:
            out.append(finding)
    return out


def normalize_compartment(subcellular: str) -> str:
    t = (subcellular or "").lower()
    mapping = [
        ("plasma membrane", "plasma_membrane"),
        ("membrane", "plasma_membrane"),
        ("dendrite", "plasma_membrane"),
        ("axon", "plasma_membrane"),
        ("er", "er"),
        ("endoplasmic", "er"),
        ("golgi", "golgi"),
        ("mitochond", "mitochondria"),
        ("nucleus", "nucleus"),
        ("nuclear", "nucleus"),
        ("vesicle", "vesicles"),
        ("endosome", "vesicles"),
    ]
    for needle, key in mapping:
        if needle in t:
            return key
    return "unknown"
