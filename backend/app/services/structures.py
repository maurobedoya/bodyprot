from __future__ import annotations

from typing import Any

import httpx


UNIPROT = "https://rest.uniprot.org"
RCSB_SEARCH = "https://search.rcsb.org/rcsbsearch/v2/query"
ALPHAFOLD = "https://alphafold.ebi.ac.uk/api/prediction"


async def resolve_uniprot(gene_or_id: str, organism: str = "Homo sapiens") -> dict[str, Any]:
    query = gene_or_id.strip()
    if not query:
        return {}
    # Direct accession
    if len(query) in {6, 10} and query.isalnum():
        url = f"{UNIPROT}/uniprotkb/{query}.json"
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(url)
            if r.status_code == 200:
                data = r.json()
                return {
                    "accession": data.get("primaryAccession"),
                    "id": data.get("uniProtkbId"),
                    "gene": query,
                    "organism": data.get("organism", {}).get("scientificName"),
                    "raw": data,
                }

    params = {
        "query": f'(gene:{query}) AND (organism_name:"{organism}") AND (reviewed:true)',
        "format": "json",
        "size": 5,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{UNIPROT}/uniprotkb/search", params=params)
        r.raise_for_status()
        results = r.json().get("results", [])
        if not results:
            return {}
        data = results[0]
        return {
            "accession": data.get("primaryAccession"),
            "id": data.get("uniProtkbId"),
            "gene": query,
            "organism": data.get("organism", {}).get("scientificName"),
            "raw": data,
        }


async def search_pdb(uniprot: str, uniprot_length: int | None = None) -> list[dict[str, Any]]:
    """Entries whose chain for this UniProt entry is the protein itself, not a short peptide of it
    (TASK-3 otherwise resolves to 14-3-3 crystals carrying only its C-terminal residues)."""
    if not uniprot:
        return []
    min_length = max(30, min(100, round((uniprot_length or 200) * 0.4)))
    query = {
        "query": {
            "type": "group",
            "logical_operator": "and",
            "nodes": [
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession",
                        "operator": "exact_match",
                        "value": uniprot,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "entity_poly.rcsb_sample_sequence_length",
                        "operator": "greater_or_equal",
                        "value": min_length,
                    },
                },
            ],
        },
        "return_type": "polymer_entity",
        "request_options": {
            "paginate": {"start": 0, "rows": 25},
            "sort": [{"sort_by": "rcsb_entry_info.resolution_combined", "direction": "asc"}],
        },
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(RCSB_SEARCH, json=query)
        if r.status_code != 200:
            return []
        hits = r.json().get("result_set", [])
        out = []
        seen: set[str] = set()
        for hit in hits:
            pdb_id = (hit.get("identifier") or "").split("_")[0]
            if not pdb_id or pdb_id in seen:
                continue
            seen.add(pdb_id)
            out.append(
                {
                    "pdb_id": pdb_id,
                    "score": hit.get("score"),
                    "download_url": f"https://files.rcsb.org/download/{pdb_id}.pdb",
                    "source": "pdb",
                }
            )
        return out


async def alphafold_model(uniprot: str) -> dict[str, Any] | None:
    if not uniprot:
        return None
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{ALPHAFOLD}/{uniprot}")
        if r.status_code != 200:
            return None
        data = r.json()
        if isinstance(data, list) and data:
            item = data[0]
        elif isinstance(data, dict):
            item = data
        else:
            return None
        return {
            "uniprot": uniprot,
            "source": "alphafold",
            "pdb_url": item.get("pdbUrl") or item.get("pdbEntryUrl"),
            "cif_url": item.get("cifUrl"),
            "model_url": item.get("pdbUrl") or item.get("cifUrl"),
            "plddt": item.get("globalMetricValue"),
            "raw": item,
        }


async def resolve_structure(gene_or_uniprot: str) -> dict[str, Any]:
    uni = await resolve_uniprot(gene_or_uniprot)
    accession = uni.get("accession") or gene_or_uniprot
    length = ((uni.get("raw") or {}).get("sequence") or {}).get("length")
    pdbs = await search_pdb(accession, length) if accession else []
    af = None if pdbs else await alphafold_model(accession)
    return {
        "uniprot": uni,
        "experimental": pdbs,
        "alphafold": af,
        "preferred": pdbs[0] if pdbs else af,
    }
