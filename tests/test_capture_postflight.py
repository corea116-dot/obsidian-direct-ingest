from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, assert_never

import pytest

from obsidian_ingest.capture_postflight import (
    CapturePostflightAdapters,
    run_capture_postflight,
)
from obsidian_ingest.index_models import IndexSyncResult
from obsidian_ingest.indexing import sync_index
from obsidian_ingest.models import CaptureOrigin, CapturePostflightState, IngestConfig
from obsidian_ingest.note_validation import validate_text
from obsidian_ingest.search import routing_search
from obsidian_ingest.storage import open_database, pending_capture_postflights
from tests.helpers import VALID_AI_NOTE

NOW = datetime(2026, 7, 28, 12, tzinfo=UTC)


def _config(tmp_path: Path) -> IngestConfig:
    return IngestConfig(
        vault=tmp_path / "vault",
        validator=Path(__file__).parents[1] / "scripts" / "validate_knowledge_note.py",
        stability_seconds=60,
        archive_days=30,
    )


def _write_note(config: IngestConfig, name: str, text: str = VALID_AI_NOTE) -> Path:
    note = config.vault / "AI 도구" / name
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(text, encoding="utf-8")
    return note.resolve()


def test_postflight_returns_searchable_when_valid_note_is_rediscovered(tmp_path: Path) -> None:
    # Given
    config = _config(tmp_path)
    note = _write_note(config, "searchable.md")

    # When
    result = run_capture_postflight(config, note, CaptureOrigin.TRUSTED_CONVERSATION, NOW)

    # Then
    assert result.state is CapturePostflightState.SEARCHABLE
    assert result.rank == 1
    assert result.issue_codes == ()
    assert result.pending_recorded is False
    with open_database(config.database) as connection:
        assert pending_capture_postflights(connection) == ()


def test_trusted_postflight_can_rediscover_a_system_note(tmp_path: Path) -> None:
    config = _config(tmp_path)
    note = config.vault / "지식 시스템" / "운영 결정.md"
    note.parent.mkdir(parents=True)
    note.write_text(VALID_AI_NOTE, encoding="utf-8")

    result = run_capture_postflight(config, note, CaptureOrigin.TRUSTED_CONVERSATION, NOW)

    assert result.state is CapturePostflightState.SEARCHABLE
    assert result.rank == 1


def test_postflight_holds_invalid_note_without_indexing(tmp_path: Path) -> None:
    # Given
    config = _config(tmp_path)
    note = _write_note(config, "invalid.md", VALID_AI_NOTE.replace("keywords: [", "keywords: [] # "))

    # When
    result = run_capture_postflight(config, note, CaptureOrigin.TRUSTED_CONVERSATION, NOW)

    # Then
    assert result.state is CapturePostflightState.HELD
    assert "metadata.keywords" in result.issue_codes
    with sqlite3.connect(config.database) as connection:
        tables = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "notes_metadata" not in tables


@dataclass(frozen=True, slots=True)
class _SyncFailureAdapters(CapturePostflightAdapters):
    def validate(self, path: Path, text: str):
        return validate_text(path, text)

    def sync(self, config: IngestConfig, now: datetime, path: Path) -> IndexSyncResult:
        return IndexSyncResult(1, 0, 0, 0, 1, now.isoformat())

    def search(self, config: IngestConfig, query: str, now: datetime):
        return routing_search(config, query, now)


def test_postflight_preserves_note_and_records_pending_when_path_sync_fails(
    tmp_path: Path,
) -> None:
    # Given
    config = _config(tmp_path)
    note = _write_note(config, "pending.md")

    # When
    result = run_capture_postflight(
        config,
        note,
        CaptureOrigin.DIRECT_INBOX,
        NOW,
        adapters=_SyncFailureAdapters(),
    )

    # Then
    assert result.state is CapturePostflightState.SAVED_INDEX_PENDING
    assert result.issue_codes == ("index.path-upsert-failed",)
    assert result.pending_recorded is True
    assert note.is_file()
    with open_database(config.database) as connection:
        rows = pending_capture_postflights(connection)
    assert [(row.note_path, row.capture_origin) for row in rows] == [
        (str(note), CaptureOrigin.DIRECT_INBOX)
    ]


def test_postflight_records_pending_when_real_bounded_search_misses_target(
    tmp_path: Path,
) -> None:
    # Given
    config = _config(tmp_path)
    for index in range(3):
        stronger = VALID_AI_NOTE.replace(
            "# 테스트 AI 도구 자동 분류",
            f"# 자동화 Codex Markdown 자료 정리 자동화 Codex {index}",
        )
        _write_note(config, f"stronger-{index}.md", stronger)
    sync_index(config, NOW)
    target = _write_note(
        config,
        "target.md",
        VALID_AI_NOTE.replace("# 테스트 AI 도구 자동 분류", "# 대상"),
    )

    # When
    result = run_capture_postflight(config, target, CaptureOrigin.DIRECT_INBOX, NOW)

    # Then
    assert result.state is CapturePostflightState.SAVED_INDEX_PENDING
    assert result.rank is None
    assert result.issue_codes == ("search.rediscovery-miss",)
    assert result.pending_recorded is True
    assert target.is_file()


def test_postflight_retry_clears_durable_pending_after_note_becomes_searchable(
    tmp_path: Path,
) -> None:
    # Given
    config = _config(tmp_path)
    for index in range(3):
        _write_note(config, f"stronger-{index}.md")
    sync_index(config, NOW)
    target = _write_note(
        config,
        "retry.md",
        VALID_AI_NOTE.replace("# 테스트 AI 도구 자동 분류", "# 대상"),
    )
    first = run_capture_postflight(config, target, CaptureOrigin.DIRECT_INBOX, NOW)
    target.write_text(
        VALID_AI_NOTE.replace(
            "# 테스트 AI 도구 자동 분류",
            "# 자동화 Codex Markdown 자료 정리 자동화 Codex 자동화 Codex",
        ),
        encoding="utf-8",
    )

    # When
    retried = run_capture_postflight(config, target, CaptureOrigin.DIRECT_INBOX, NOW)

    # Then
    assert first.state is CapturePostflightState.SAVED_INDEX_PENDING
    assert retried.state is CapturePostflightState.SEARCHABLE
    with open_database(config.database) as connection:
        assert pending_capture_postflights(connection) == ()


@pytest.mark.parametrize(
    ("path_kind", "issue_code"),
    [
        ("outside", "postflight.path-outside-vault"),
        ("excluded", "postflight.path-excluded"),
        ("missing", "postflight.note-missing"),
    ],
)
def test_postflight_holds_unsafe_or_missing_path_without_creating_index(
    tmp_path: Path,
    path_kind: Literal["outside", "excluded", "missing"],
    issue_code: str,
) -> None:
    # Given
    config = _config(tmp_path)
    config.vault.mkdir()
    match path_kind:
        case "outside":
            note = tmp_path / "outside.md"
            note.write_text(VALID_AI_NOTE, encoding="utf-8")
        case "excluded":
            note = config.vault / "수신함" / "excluded.md"
            note.parent.mkdir()
            note.write_text(VALID_AI_NOTE, encoding="utf-8")
        case "missing":
            note = config.vault / "AI 도구" / "missing.md"
        case unreachable:
            assert_never(unreachable)

    # When
    result = run_capture_postflight(
        config,
        note.resolve(),
        CaptureOrigin.TRUSTED_CONVERSATION,
        NOW,
    )

    # Then
    assert result.state is CapturePostflightState.HELD
    assert result.issue_codes == (issue_code,)
    assert not config.state_dir.exists()


def test_postflight_keeps_saved_note_when_corrupt_database_blocks_pending_write(
    tmp_path: Path,
) -> None:
    # Given
    config = _config(tmp_path)
    note = _write_note(config, "corrupt-index.md")
    config.state_dir.mkdir()
    config.database.write_bytes(b"not-a-sqlite-database")

    # When
    result = run_capture_postflight(config, note, CaptureOrigin.DIRECT_INBOX, NOW)

    # Then
    assert result.state is CapturePostflightState.SAVED_INDEX_PENDING
    assert result.issue_codes == (
        "index.path-upsert-failed",
        "storage.pending-write-failed",
    )
    assert result.pending_recorded is False
    assert note.is_file()


def test_postflight_detects_stale_indexed_content_without_full_sync(
    tmp_path: Path,
) -> None:
    # Given
    config = _config(tmp_path)
    original = VALID_AI_NOTE.replace(
        "keywords: [자동화, AI, automation, Codex]",
        "keywords: [초기한글, AlphaEnglish, ToolOne, TechOne]",
    ).replace(
        "use_when: [Markdown 자료를 자동 정리할 때]",
        "use_when: [초기검색용어]",
    )
    changed = original.replace(
        "keywords: [초기한글, AlphaEnglish, ToolOne, TechOne]",
        "keywords: [변경한글, BravoEnglish, ToolTwo, TechTwo]",
    ).replace(
        "use_when: [초기검색용어]",
        "use_when: [변경검색용어]",
    )
    note = _write_note(config, "stale.md", original)
    sync_index(config, NOW)
    before = note.stat()
    note.write_text(changed, encoding="utf-8")
    os.utime(note, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert note.stat().st_size == before.st_size

    # When
    result = run_capture_postflight(config, note, CaptureOrigin.DIRECT_INBOX, NOW)

    # Then
    assert result.state is CapturePostflightState.SAVED_INDEX_PENDING
    assert result.issue_codes == ("search.rediscovery-miss",)
    assert result.pending_recorded is True
    assert note.is_file()
