from pathlib import Path

import fitz

from app.services.pdf_parser import estimate_tokens, parse_pdf
from app.services.validate import quote_in_corpus


def test_parse_pdf_page_markers(tmp_path: Path):
    pdf_path = tmp_path / "10.1234_example.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "TREK-1 is expressed in hippocampus.")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Second page mentions DRG neurons.")
    doc.save(pdf_path)
    doc.close()

    parsed = parse_pdf(pdf_path, doi="10.1234/example", title="Example")
    assert "[[DOI:10.1234/example | p.1]]" in parsed.text
    assert "[[DOI:10.1234/example | p.2]]" in parsed.text
    assert parsed.paper.page_count == 2
    assert estimate_tokens(parsed.text) > 0


def test_quote_in_corpus():
    corpus = "Hello [[DOI:x | p.1]]\nTREK-1 is expressed in hippocampus.\n"
    assert quote_in_corpus("TREK-1 is expressed in hippocampus.", corpus)
    assert not quote_in_corpus("This quote does not exist anywhere.", corpus)
