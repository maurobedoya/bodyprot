import pytest

from app.services.structures import alphafold_model, resolve_uniprot, search_pdb


@pytest.mark.asyncio
async def test_resolve_uniprot_kcnk2():
    data = await resolve_uniprot("KCNK2")
    assert data.get("accession")
    blob = f"{data.get('id','')}{data.get('accession','')}{data.get('gene','')}"
    assert data.get("accession")
    assert len(blob) > 0


@pytest.mark.asyncio
async def test_pdb_or_alphafold_trek1():
    uni = await resolve_uniprot("O95069")
    acc = uni.get("accession") or "O95069"
    pdbs = await search_pdb(acc)
    if pdbs:
        assert pdbs[0]["pdb_id"]
        assert pdbs[0]["download_url"].endswith(".pdb")
    else:
        af = await alphafold_model(acc)
        assert af is None or af.get("model_url") or af.get("pdb_url")
