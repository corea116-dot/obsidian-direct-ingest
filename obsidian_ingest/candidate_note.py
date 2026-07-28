from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .extraction import ExtractionResult
from .models import Classification


def with_original_content(
    classification: Classification, source: Path, sha256: str, extraction: ExtractionResult
) -> Classification:
    if source.suffix.lower() == ".md":
        return classification
    lines = extraction.markdown.splitlines()
    closing = next((index for index, line in enumerate(lines[1:], 1) if line == "---"), -1)
    body = "\n".join(lines[closing + 1 :]).removeprefix("# 추출 원문\n\n").strip()
    metadata = "\n".join(
        (
            "### 원본 파일 정보",
            f"- 파일명: `{source.name}`",
            f"- 형식: `{source.suffix.lower().removeprefix('.')}`",
            f"- SHA-256: `{sha256}`",
            f"- 추출기: `{extraction.method}`",
            f"- OCR 사용: `{'예' if extraction.used_ocr else '아니오'}`",
        )
    )
    markdown = f"{classification.markdown.rstrip()}\n\n## 원본 추출 내용\n\n{metadata}\n\n{body}\n"
    return replace(classification, markdown=markdown)
