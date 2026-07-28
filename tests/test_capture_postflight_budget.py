from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from obsidian_ingest.capture_postflight import run_capture_postflight
from obsidian_ingest.index_models import IndexSyncResult, SearchResult
from obsidian_ingest.indexing import sync_index
from obsidian_ingest.models import (
    CaptureOrigin,
    CapturePostflightState,
    IngestConfig,
)
from obsidian_ingest.note_validation import ValidationReport, validate_text
from obsidian_ingest.search import routing_search
from tests.helpers import VALID_AI_NOTE


class CountingAdapters:
    validate_count: int
    sync_count: int
    search_count: int

    def __init__(self) -> None:
        self.validate_count = 0
        self.sync_count = 0
        self.search_count = 0

    def validate(self, path: Path, text: str) -> ValidationReport:
        self.validate_count += 1
        return validate_text(path, text)

    def sync(self, config: IngestConfig, now: datetime, path: Path) -> IndexSyncResult:
        self.sync_count += 1
        return sync_index(config, now, path=path)

    def search(self, config: IngestConfig, query: str, now: datetime) -> SearchResult:
        self.search_count += 1
        return routing_search(config, query, now)


def test_postflight_uses_one_bounded_attempt_per_stage_without_vault_enumeration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = vault / "AI 도구" / "budget.md"
    note.parent.mkdir(parents=True)
    note.write_text(VALID_AI_NOTE, encoding="utf-8")
    config = IngestConfig(vault, tmp_path / "validator.py", 60, 30)
    adapters = CountingAdapters()

    def forbidden_enumeration(_path: Path, _pattern: str):
        raise AssertionError("postflight must not enumerate the vault")

    monkeypatch.setattr(Path, "rglob", forbidden_enumeration)

    # When
    result = run_capture_postflight(
        config,
        note.resolve(),
        CaptureOrigin.TRUSTED_CONVERSATION,
        datetime(2026, 7, 28, tzinfo=UTC),
        adapters=adapters,
    )

    # Then
    assert result.state is CapturePostflightState.SEARCHABLE
    assert result.rank == 1
    assert (adapters.validate_count, adapters.sync_count, adapters.search_count) == (1, 1, 1)
