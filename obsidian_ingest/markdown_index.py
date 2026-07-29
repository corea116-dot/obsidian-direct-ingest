from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .index_models import IndexedNote
from .storage import urls_in_text

H1_PATTERN = re.compile(r"^# (.+)$", re.MULTILINE)
HEADING_PATTERN = re.compile(r"^#{1,6} (.+)$", re.MULTILINE)
CARD_PATTERN = re.compile(r"^## (?:지식 검색 카드|AI 검색 카드)\s*$", re.MULTILINE)
SUMMARY_PATTERN = re.compile(r"\*\*한 줄 결론:\*\*\s*(.+)$", re.MULTILINE)
FRONTMATTER_FIELD_PATTERN = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$")


def read_indexed_note(vault: Path, path: Path, mtime_ns: int, size_bytes: int) -> IndexedNote:
    return parse_indexed_note(
        path.relative_to(vault).as_posix(),
        path.read_text(encoding="utf-8"),
        mtime_ns,
        size_bytes,
    )


def parse_indexed_note(note_path: str, text: str, mtime_ns: int, size_bytes: int) -> IndexedNote:
    metadata = _frontmatter(text)
    title_match = H1_PATTERN.search(text)
    title = title_match.group(1).strip() if title_match else Path(note_path).stem
    card = _search_card(text)
    summary_match = SUMMARY_PATTERN.search(card)
    summary = summary_match.group(1).strip() if summary_match else ""
    return IndexedNote(
        note_path=note_path,
        mtime_ns=mtime_ns,
        size_bytes=size_bytes,
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        title=title,
        domain=metadata.get("domain", ""),
        category=metadata.get("category", ""),
        resource_type=metadata.get("resource_type", metadata.get("type", "")),
        project_id=metadata.get("project_id", ""),
        related_projects=metadata.get("related_projects", ""),
        source_repository=metadata.get("source_repository", ""),
        ownership=metadata.get("ownership", ""),
        keywords=metadata.get("keywords", ""),
        use_when=metadata.get("use_when", ""),
        status=metadata.get("status", ""),
        source_verification=metadata.get("source_verification", ""),
        aliases=metadata.get("aliases", ""),
        summary=summary,
        search_card=card,
        headings="\n".join(match.group(1).strip() for match in HEADING_PATTERN.finditer(text)),
        body=text,
        urls=tuple(sorted(urls_in_text(text))),
    )


def _frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        match = FRONTMATTER_FIELD_PATTERN.fullmatch(line)
        if match is not None:
            fields[match.group(1)] = match.group(2).strip()
    return {}


def _search_card(text: str) -> str:
    match = CARD_PATTERN.search(text)
    if match is None:
        return ""
    following = text[match.end() :]
    next_heading = re.search(r"^## ", following, flags=re.MULTILINE)
    if next_heading is None:
        return following.strip()
    return following[: next_heading.start()].strip()
