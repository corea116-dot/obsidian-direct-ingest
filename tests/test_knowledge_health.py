from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from obsidian_ingest.indexing import sync_index
from obsidian_ingest.knowledge_health import check_knowledge_health
from tests.helpers import config_for

NOW = datetime(2026, 7, 27, 12, tzinfo=UTC)


def _note(
    title: str,
    *,
    status: str = "adopted",
    reviewed: str = "2026-07-27",
    body: str = "",
    url: str = "",
) -> str:
    return (
        "---\n"
        "type: knowledge-resource\n"
        "domain: 개발\n"
        "projects: [direct-ingest]\n"
        "keywords: [Obsidian, SQLite]\n"
        f"status: {status}\n"
        "source_verification: verified\n"
        f"last_reviewed: {reviewed}\n"
        "---\n\n"
        f"# {title}\n\n{body}\n{url}\n"
    )


def _indexed_vault(tmp_path: Path, notes: dict[str, str], *, synced_at: datetime = NOW) -> Path:
    config = config_for(tmp_path)
    for relative, text in notes.items():
        path = config.vault / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    sync_index(config, synced_at)
    return config.vault


def test_reports_broken_links_duplicates_orphans_and_overlap_deterministically(
    tmp_path: Path,
) -> None:
    # Given
    vault = _indexed_vault(
        tmp_path,
        {
            "자료/a.md": _note(
                "같은 제목",
                body="[[없는 문서]]",
                url="https://example.com/shared",
            ),
            "자료/b.md": _note(
                "같은 제목",
                url="https://example.com/shared",
            ),
        },
    )

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    assert result.status == "ok"
    assert result.candidate_count >= 6
    assert tuple((item.severity, item.path) for item in result.candidates) == tuple(
        sorted((item.severity, item.path) for item in result.candidates)
    )
    assert {"broken-link", "duplicate-title", "duplicate-url", "orphan", "synthesis-overlap"} <= {
        item.kind for item in result.candidates
    }


def test_review_age_includes_120_days_but_excludes_119_days(tmp_path: Path) -> None:
    # Given
    vault = _indexed_vault(
        tmp_path,
        {
            "자료/119.md": _note("119일", reviewed=(NOW - timedelta(days=119)).date().isoformat()),
            "자료/120.md": _note("120일", reviewed=(NOW - timedelta(days=120)).date().isoformat()),
        },
    )

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    stale_paths = {item.path for item in result.candidates if item.kind == "stale-review"}
    assert stale_paths == {"자료/120.md"}


@pytest.mark.parametrize("status", ["archived", "rejected", "discarded"])
def test_review_age_excludes_terminal_statuses(tmp_path: Path, status: str) -> None:
    # Given
    vault = _indexed_vault(
        tmp_path,
        {"자료/terminal.md": _note("종료", status=status, reviewed="2020-01-01")},
    )

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    assert not any(item.kind == "stale-review" for item in result.candidates)


def test_missing_metadata_is_reported_without_reading_markdown_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    vault = _indexed_vault(tmp_path, {"자료/missing.md": "# 메타데이터 없음\n"})

    def forbidden(*_args: Path | str, **_kwargs: Path | str) -> None:
        raise AssertionError("knowledge check must use only the SQLite snapshot")

    monkeypatch.setattr(Path, "rglob", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr("obsidian_ingest.indexing.sync_index", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    assert result.status == "ok"
    assert result.model_calls == 0
    assert result.filesystem_reads == 0
    assert any(item.kind == "missing-metadata" for item in result.candidates)


def test_candidates_are_capped_at_ten_and_report_truncation(tmp_path: Path) -> None:
    # Given
    vault = _indexed_vault(
        tmp_path,
        {f"자료/{index:02}.md": "# 메타데이터 없음\n" for index in range(12)},
    )

    # When
    first = check_knowledge_health(vault, NOW)
    second = check_knowledge_health(vault, NOW)

    # Then
    assert first.candidate_count > 10
    assert first.returned_count == 10
    assert first.truncated is True
    assert first.candidates == second.candidates


def test_stale_index_returns_status_only_without_repair(tmp_path: Path) -> None:
    # Given
    vault = _indexed_vault(
        tmp_path,
        {"자료/a.md": _note("오래된 색인")},
        synced_at=NOW - timedelta(hours=27),
    )

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    assert result.status == "index-stale"
    assert result.candidate_count == 0
    assert result.candidates == ()


@pytest.mark.parametrize("index_state", ["missing", "corrupt"])
def test_unavailable_index_returns_status_only(tmp_path: Path, index_state: str) -> None:
    # Given
    vault = tmp_path / "vault"
    database = vault / ".obsidian-ingest" / "state.sqlite3"
    if index_state == "corrupt":
        database.parent.mkdir(parents=True)
        database.write_bytes(b"not sqlite")

    # When
    result = check_knowledge_health(vault, NOW)

    # Then
    assert result.status == "index-unavailable"
    assert result.model_calls == 0
    assert result.filesystem_reads == 0
    assert result.candidate_count == 0


def test_read_only_connection_cannot_write(tmp_path: Path) -> None:
    # Given
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("읽기 전용")})

    # When
    result = check_knowledge_health(vault, NOW)
    with sqlite3.connect(
        f"file:{vault / '.obsidian-ingest' / 'state.sqlite3'}?mode=ro", uri=True
    ) as connection:
        connection.execute("PRAGMA query_only = ON")
        query_only = connection.execute("PRAGMA query_only").fetchone()

    # Then
    assert result.status == "ok"
    assert query_only == (1,)
