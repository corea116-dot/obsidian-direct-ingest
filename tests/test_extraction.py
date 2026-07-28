from __future__ import annotations

from pathlib import Path

import pytest

from obsidian_ingest.extraction import ExtractionError, extract_to_markdown


def test_extracts_utf8_text_with_source_provenance(tmp_path: Path) -> None:
    source = tmp_path / "메모.txt"
    output = tmp_path / "extracted.md"
    source.write_text("첫 줄\n둘째 줄", encoding="utf-8")

    result = extract_to_markdown(source, output, "a" * 64)

    assert result.method == "utf-8"
    assert result.used_ocr is False
    markdown = output.read_text(encoding="utf-8")
    assert 'source_original_name: "메모.txt"' in markdown
    assert "source_format: txt" in markdown
    assert f'source_sha256: "{"a" * 64}"' in markdown
    assert "첫 줄\n둘째 줄" in markdown


def test_holds_an_unsupported_file_without_creating_markdown(tmp_path: Path) -> None:
    source = tmp_path / "archive.zip"
    output = tmp_path / "extracted.md"
    source.write_bytes(b"PK")

    with pytest.raises(ExtractionError, match="unsupported-format"):
        extract_to_markdown(source, output, "b" * 64)

    assert not output.exists()
