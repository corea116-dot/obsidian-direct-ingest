from __future__ import annotations

import os
from pathlib import Path

import pytest

import obsidian_ingest.readonly_index as readonly
from obsidian_ingest.knowledge_health import check_knowledge_health
from obsidian_ingest.search import retrieve_notes, search_notes
from tests.test_knowledge_health import NOW, _indexed_vault, _note
from tests.test_search_index import _config


@pytest.mark.parametrize("failure_at", [1, 2])
def test_fstat_failure_closes_descriptor_and_all_consumers_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_at: int,
) -> None:
    # Given
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("Resource")})
    config = _config(tmp_path)
    original_fstat = os.fstat
    calls = 0

    def injected_fstat(descriptor: int) -> os.stat_result:
        nonlocal calls
        calls += 1
        if calls == failure_at:
            raise OSError("injected fstat failure")
        return original_fstat(descriptor)

    monkeypatch.setattr(readonly.os, "fstat", injected_fstat)

    # When
    before = len(os.listdir("/dev/fd"))
    health = check_knowledge_health(vault, NOW)
    after_health = len(os.listdir("/dev/fd"))
    calls = 0
    search = search_notes(config, "Resource", NOW)
    after_search = len(os.listdir("/dev/fd"))
    calls = 0
    retrieved = retrieve_notes(config, (1,), "Resource", 0)
    after_retrieve = len(os.listdir("/dev/fd"))

    # Then
    assert health.status == "index-unavailable"
    assert search.cards == ()
    assert search.fallback_used is False
    assert retrieved.excerpts == ()
    assert (after_health, after_search, after_retrieve) == (before, before, before)
