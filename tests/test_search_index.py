from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from obsidian_ingest.indexing import sync_index
from obsidian_ingest.models import IngestConfig
from obsidian_ingest.search import retrieve_notes, routing_search, search_notes
from obsidian_ingest.storage import open_database


def _config(tmp_path: Path) -> IngestConfig:
    return IngestConfig(
        vault=tmp_path / "vault",
        validator=tmp_path / "validator.py",
        stability_seconds=60,
        archive_days=30,
    )


def _write_note(
    config: IngestConfig,
    name: str,
    title: str,
    summary: str,
    body: str,
    *,
    status: str = "adopted",
) -> Path:
    note = config.vault / "AI 도구" / name
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(
        f"""---
domain: ai
category: ai-tool
resource_type: tool
related_projects: [vault]
keywords: [Obsidian, 자동화, Codex]
use_when: [자료를 정리할 때]
status: {status}
source_verification: verified
aliases: [자동 정리]
url: https://example.com/{name}
---

# {title}

## 지식 검색 카드

- **한 줄 결론:** {summary}
- **사용 시점:** Obsidian 자료를 찾을 때
- **할 수 있는 일:** 관련 노트를 찾는다.

## 적용 방법

{body}
""",
        encoding="utf-8",
    )
    return note


def test_incremental_sync_reads_only_new_or_modified_notes(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    first = _write_note(config, "first.md", "첫 번째", "첫 요약", "첫 본문")
    second = _write_note(config, "second.md", "두 번째", "둘 요약", "둘 본문")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    second.write_text(second.read_text(encoding="utf-8") + "\n수정됨", encoding="utf-8")
    os.utime(second, ns=(second.stat().st_atime_ns, second.stat().st_mtime_ns + 1_000_000))

    reads: list[Path] = []
    original_read_text = Path.read_text

    def track_read(self: Path, *args, **kwargs) -> str:
        if self.suffix == ".md":
            reads.append(self)
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track_read)

    result = sync_index(config, now + timedelta(minutes=1))

    assert result.read_count == 1
    assert reads == [second]
    assert first not in reads


def test_search_reads_only_the_existing_fts_index(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    _write_note(config, "tool.md", "Obsidian 자동화", "수신함 자동 정리", "관련 본문")
    sync_index(config, datetime(2026, 7, 26, tzinfo=UTC))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("search must not inspect Markdown files")

    monkeypatch.setattr(Path, "rglob", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    result = search_notes(config, "Obsidian 자동화", datetime(2026, 7, 26, tzinfo=UTC))

    assert result.cards[0].title == "Obsidian 자동화"
    assert result.fallback_used is False


def test_search_combines_korean_trigram_matches_and_prioritizes_title(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _write_note(
        config,
        "title.md",
        "옵시디언 자동화",
        "제목에서 찾는 자동화",
        "짧은 본문",
    )
    _write_note(
        config,
        "body.md",
        "다른 자료",
        "일반 요약",
        "옵시디언 자동화가 본문에만 있다.",
    )
    sync_index(config, datetime(2026, 7, 26, tzinfo=UTC))

    compact = search_notes(config, "옵시디언자동화", datetime(2026, 7, 26, tzinfo=UTC))
    spaced = search_notes(config, "옵시디언 자동화", datetime(2026, 7, 26, tzinfo=UTC))

    assert compact.cards[0].title == "옵시디언 자동화"
    assert spaced.cards[0].title == "옵시디언 자동화"


def test_search_card_and_retrieval_budgets_are_hard_limited(tmp_path: Path) -> None:
    config = _config(tmp_path)
    for index in range(10):
        _write_note(
            config,
            f"note-{index}.md",
            f"자동화 노트 {index}",
            "짧은 요약",
            "## 관련 자동화\n" + "나" * 8_000,
        )
    sync_index(config, datetime(2026, 7, 26, tzinfo=UTC))

    search = search_notes(config, "자동화", datetime(2026, 7, 26, tzinfo=UTC))
    retrieved = retrieve_notes(
        config,
        tuple(card.note_id for card in search.cards),
        "자동화",
        search.chars_used,
    )

    assert search.candidate_count == 10
    assert len(search.cards) == 8
    assert search.chars_used <= 4_000
    assert len(retrieved.excerpts) <= 3
    assert retrieved.excerpt_chars <= 11_000
    assert all(item.chars_used <= 6_000 for item in retrieved.excerpts)
    assert retrieved.total_chars <= 15_000


def test_stale_index_is_reported_without_automatic_sync(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    _write_note(config, "tool.md", "Codex 색인", "색인 요약", "색인 본문")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    with open_database(config.database) as connection:
        connection.execute(
            "UPDATE index_state SET value = ? WHERE key = 'last_successful_sync_at'",
            ((now - timedelta(hours=27)).isoformat(),),
        )

    def forbidden(*_args, **_kwargs):
        raise AssertionError("stale search must not synchronize")

    monkeypatch.setattr(Path, "rglob", forbidden)
    result = search_notes(config, "Codex", now)

    assert result.index_stale is True
    assert result.cards[0].title == "Codex 색인"


def test_search_excludes_system_notes_unless_explicitly_requested(tmp_path: Path) -> None:
    config = _config(tmp_path)
    system_note = config.vault / "지식 시스템" / "운영 색인.md"
    system_note.parent.mkdir(parents=True, exist_ok=True)
    system_note.write_text(
        "---\nkeywords: [내부운영]\nstatus: adopted\nsource_verification: verified\n---\n\n"
        "# 내부 운영 색인\n\n## 지식 검색 카드\n\n- **한 줄 결론:** 내부 운영 문서다.\n",
        encoding="utf-8",
    )
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)

    default_result = search_notes(config, "내부운영", now)
    system_result = search_notes(config, "내부운영", now, include_system=True)

    assert default_result.cards == ()
    assert system_result.cards[0].title == "내부 운영 색인"


def test_routing_search_has_a_smaller_budget_and_never_uses_file_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    """Given an unavailable FTS index, when routing, then it returns no cards without scanning Markdown."""
    # Given
    config = _config(tmp_path)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("routing search must not scan the vault")

    monkeypatch.setattr(Path, "rglob", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    # When
    unavailable = routing_search(config, "Obsidian 운영", datetime(2026, 7, 26, tzinfo=UTC))

    # Then
    assert unavailable.cards == ()
    assert unavailable.candidate_count == 0
    assert unavailable.max_chars == 2_000
    assert unavailable.fallback_used is False


def test_routing_search_limits_cards_to_three_and_two_thousand_characters(tmp_path: Path) -> None:
    """Given many matching notes, when routing, then only the bounded card context is returned."""
    # Given
    config = _config(tmp_path)
    for index in range(12):
        _write_note(
            config,
            f"routing-{index}.md",
            f"Obsidian 운영 {index}",
            "운영 결정을 찾기 위한 긴 요약 " * 20,
            "관련 본문",
        )
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)

    # When
    result = routing_search(config, "Obsidian 운영", now)

    # Then
    assert result.candidate_count == 10
    assert len(result.cards) == 3
    assert result.chars_used <= 2_000
    assert result.fallback_used is False


def test_path_sync_removes_only_a_deleted_note_from_the_index(tmp_path: Path, monkeypatch) -> None:
    """Given one indexed note was deleted, when syncing its path, then only that index row is removed."""
    # Given
    config = _config(tmp_path)
    deleted = _write_note(config, "deleted.md", "삭제 대상", "삭제 요약", "삭제 본문")
    retained = _write_note(config, "retained.md", "유지 대상", "유지 요약", "유지 본문")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    deleted.unlink()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("single-path deletion must not enumerate or read other notes")

    monkeypatch.setattr(Path, "rglob", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)

    # When
    result = sync_index(config, now + timedelta(minutes=1), path=deleted)

    # Then
    assert result.scanned_count == 0
    assert result.read_count == 0
    assert result.removed_count == 1
    assert all(
        card.title != "삭제 대상"
        for card in search_notes(config, "삭제 대상", now + timedelta(minutes=1)).cards
    )
    assert search_notes(config, "유지 대상", now + timedelta(minutes=1)).cards[0].title == "유지 대상"
    assert retained.is_file()
