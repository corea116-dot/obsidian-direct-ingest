from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from obsidian_ingest.indexing import sync_index
from obsidian_ingest.knowledge_health import check_knowledge_health
from obsidian_ingest.search import retrieve_notes, search_notes
from tests.test_knowledge_health import NOW, _indexed_vault, _note
from tests.test_search_index import _config, _write_note


def test_empty_domain_never_creates_overlap_or_breaks_count_invariant(tmp_path: Path) -> None:
    vault = _indexed_vault(
        tmp_path,
        {
            "자료/a.md": _note("A", domain="", body="[[B]]"),
            "자료/b.md": _note("B", domain="", body="[[A]]"),
        },
    )

    result = check_knowledge_health(vault, NOW)

    assert not any(item.kind == "synthesis-overlap" for item in result.candidates)
    assert result.candidate_count >= result.returned_count


def test_rollback_journal_snapshot_is_rejected_without_side_effects(tmp_path: Path) -> None:
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("Journal")})
    state = vault / ".obsidian-ingest"
    journal = state / "state.sqlite3-journal"
    writer = sqlite3.connect(state / "state.sqlite3")
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO index_state(key, value) VALUES('journal_probe', 'active')")
    assert journal.is_file()
    before = tuple(sorted(path.name for path in state.iterdir()))

    result = check_knowledge_health(vault, NOW)
    after = tuple(sorted(path.name for path in state.iterdir()))

    writer.close()
    assert result.status == "index-unavailable"
    assert after == before


def test_health_rejects_wrong_schema_version(tmp_path: Path) -> None:
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("Schema")})
    with sqlite3.connect(vault / ".obsidian-ingest" / "state.sqlite3") as connection:
        connection.execute("UPDATE index_state SET value='999' WHERE key='schema_version'")

    result = check_knowledge_health(vault, NOW)

    assert result.status == "index-unavailable"


def test_database_swap_before_connect_does_not_disclose_external_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = _indexed_vault(
        tmp_path / "local",
        {"자료/local.md": _note("Local", body="[[Local]]")},
    )
    external = _indexed_vault(
        tmp_path / "external",
        {"자료/secret.md": "# external secret without metadata\n"},
    )
    database = local / ".obsidian-ingest" / "state.sqlite3"
    held = database.with_suffix(".held")
    external_database = external / ".obsidian-ingest" / "state.sqlite3"
    original_connect = sqlite3.connect
    swapped = False

    def swap_then_connect(*args, **kwargs):
        nonlocal swapped
        if not swapped and kwargs.get("uri") is True:
            database.rename(held)
            database.symlink_to(external_database)
            swapped = True
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", swap_then_connect)

    result = check_knowledge_health(local, NOW)

    assert result.status == "ok"
    assert all(item.path != "자료/secret.md" for item in result.candidates)


def test_search_and_retrieve_support_special_uri_characters(tmp_path: Path) -> None:
    config = _config(tmp_path / "vault ?#%")
    _write_note(config, "special.md", "특수 경로", "특수 요약", "특수 본문")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)

    search = search_notes(config, "특수 경로", now)
    retrieved = retrieve_notes(config, (search.cards[0].note_id,), "특수", 0)

    assert search.cards[0].title == "특수 경로"
    assert search.fallback_used is False
    assert retrieved.excerpts[0].title == "특수 경로"


@pytest.mark.parametrize(
    "unsafe_kind",
    ["state-symlink", "database-symlink", "wal", "shm", "journal"],
)
def test_unsafe_index_never_triggers_markdown_fallback_or_retrieval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsafe_kind: str
) -> None:
    config = _config(tmp_path / "local")
    _write_note(config, "local.md", "Local Secret", "local", "local")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    database = config.database
    if unsafe_kind in {"state-symlink", "database-symlink"}:
        external = _config(tmp_path / "external")
        _write_note(external, "external.md", "External Secret", "external", "external")
        sync_index(external, now)
        if unsafe_kind == "state-symlink":
            config.state_dir.rename(config.vault / ".state-held")
            config.state_dir.symlink_to(external.state_dir, target_is_directory=True)
        else:
            database.unlink()
            database.symlink_to(external.database)
    else:
        Path(f"{database}-{unsafe_kind}").write_bytes(b"active sidecar")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("unsafe index must not scan Markdown")

    monkeypatch.setattr(Path, "read_text", forbidden)

    search = search_notes(config, "Secret", now)
    retrieved = retrieve_notes(config, (1,), "Secret", 0)

    assert search.cards == ()
    assert search.fallback_used is False
    assert retrieved.excerpts == ()


def test_search_and_retrieve_reject_wrong_schema_without_fallback(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _write_note(config, "schema.md", "Schema", "schema", "schema")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    with sqlite3.connect(config.database) as connection:
        connection.execute("UPDATE index_state SET value='999' WHERE key='schema_version'")

    search = search_notes(config, "Schema", now)
    retrieved = retrieve_notes(config, (1,), "Schema", 0)

    assert search.cards == ()
    assert search.fallback_used is False
    assert retrieved.excerpts == ()


def test_search_database_swap_before_connect_keeps_original_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path / "local")
    _write_note(config, "local.md", "Original Snapshot", "shared", "shared")
    now = datetime(2026, 7, 26, tzinfo=UTC)
    sync_index(config, now)
    external = _config(tmp_path / "external")
    _write_note(external, "secret.md", "External Snapshot", "shared", "shared")
    sync_index(external, now)
    database = config.database
    held = database.with_suffix(".held")
    original_connect = sqlite3.connect
    swapped = False

    def swap_then_connect(*args, **kwargs):
        nonlocal swapped
        if not swapped and kwargs.get("uri") is True:
            database.rename(held)
            database.symlink_to(external.database)
            swapped = True
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", swap_then_connect)

    result = search_notes(config, "shared", now)

    assert result.cards[0].title == "Original Snapshot"
