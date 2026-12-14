from app.models.schema import EXTRACTION_JSON_SCHEMA, ExtractionResult


def test_extraction_schema_strict_keys():
    assert EXTRACTION_JSON_SCHEMA["type"] == "object"
    assert EXTRACTION_JSON_SCHEMA["additionalProperties"] is False
    assert "findings" in EXTRACTION_JSON_SCHEMA["required"]


def test_extraction_result_parses_demo():
    from pathlib import Path

    # one folder per demo: demo/<id>/results.json
    files = sorted((Path(__file__).resolve().parents[2] / "demo").glob("*/results.json"))
    assert files, "no demo/<id>/results.json found"
    for demo in files:
        result = ExtractionResult.model_validate_json(demo.read_text(encoding="utf-8"))
        assert result.findings, demo
        assert result.findings[0].source.doi
        assert result.findings[0].quote
        assert result.paper_count >= 1
