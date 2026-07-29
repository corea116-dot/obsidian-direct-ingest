from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import obsidian_ingest.knowledge_candidates as candidate_scan
from obsidian_ingest.index_models import KnowledgeCandidate, KnowledgeHealthResult
from obsidian_ingest.indexing import sync_index
from obsidian_ingest.knowledge_health import check_knowledge_health, knowledge_health_payload
from tests.helpers import config_for

NOW = datetime(2026, 7, 27, 12, tzinfo=UTC)


def _note(
    title: str,
    *,
    domain: str = "개발",
    status: str = "adopted",
    reviewed: str = "2026-07-27",
    body: str = "",
    url: str = "",
) -> str:
    return (
        "---\n"
        "type: knowledge-resource\n"
        f"domain: {domain}\n"
        "related_projects: [direct-ingest]\n"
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


def test_special_uri_characters_open_only_the_intended_snapshot(tmp_path: Path) -> None:
    vault = _indexed_vault(tmp_path / "vault ?#% 경로", {"자료/a.md": _note("특수 경로")})
    parent = vault.parent
    before = tuple(sorted(path.name for path in parent.iterdir()))

    result = check_knowledge_health(vault, NOW)

    assert result.status == "ok"
    assert tuple(sorted(path.name for path in parent.iterdir())) == before


@pytest.mark.parametrize("link_kind", ["state", "database"])
def test_external_index_symlinks_are_rejected_without_disclosure(
    tmp_path: Path, link_kind: str
) -> None:
    external = _indexed_vault(tmp_path / "external", {"자료/secret.md": _note("비밀")})
    vault = tmp_path / "local" / "vault"
    vault.mkdir(parents=True)
    state = vault / ".obsidian-ingest"
    if link_kind == "state":
        state.symlink_to(external / ".obsidian-ingest", target_is_directory=True)
    else:
        state.mkdir()
        (state / "state.sqlite3").symlink_to(external / ".obsidian-ingest" / "state.sqlite3")
    before = tuple(sorted(path.name for path in (external / ".obsidian-ingest").iterdir()))

    result = check_knowledge_health(vault, NOW)

    assert result.status == "index-unavailable"
    assert result.candidates == ()
    assert tuple(sorted(path.name for path in (external / ".obsidian-ingest").iterdir())) == before


def test_wal_snapshot_is_rejected_without_directory_side_effects(tmp_path: Path) -> None:
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("WAL")})
    database = vault / ".obsidian-ingest" / "state.sqlite3"
    writer = sqlite3.connect(database)
    writer.execute("PRAGMA journal_mode = WAL")
    writer.execute("UPDATE index_state SET value = value WHERE key = 'schema_version'")
    writer.commit()
    before = tuple(sorted(path.name for path in database.parent.iterdir()))

    result = check_knowledge_health(vault, NOW)
    after = tuple(sorted(path.name for path in database.parent.iterdir()))
    writer.close()

    assert result.status == "index-unavailable"
    assert after == before


@pytest.mark.parametrize("timestamp", ["2026-07-27T12:00:00", "not-a-timestamp"])
def test_naive_or_invalid_sync_timestamp_is_stale(tmp_path: Path, timestamp: str) -> None:
    vault = _indexed_vault(tmp_path, {"자료/a.md": _note("시간")})
    with sqlite3.connect(vault / ".obsidian-ingest" / "state.sqlite3") as connection:
        connection.execute(
            "UPDATE index_state SET value=? WHERE key='last_successful_sync_at'", (timestamp,)
        )

    result = check_knowledge_health(vault, NOW)

    assert result.status == "index-stale"


def test_uppercase_markdown_suffix_resolves_internal_link(tmp_path: Path) -> None:
    vault = _indexed_vault(
        tmp_path,
        {
            "자료/source.md": _note("Source", body="[[Target.MD]]"),
            "자료/target.md": _note("Target", body="[[Source]]"),
        },
    )

    result = check_knowledge_health(vault, NOW)

    assert not any(item.kind == "broken-link" for item in result.candidates)


def test_large_overlap_counts_exactly_without_materializing_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count = 1_500
    notes = {
        f"자료/{index:04}.md": _note(
            f"N{index:04}", body=f"[[N{(index + 1) % count:04}]]"
        )
        for index in range(count)
    }
    vault = _indexed_vault(tmp_path, notes)
    original = KnowledgeCandidate
    constructed = 0

    def bounded_candidate(
        severity: int, kind: str, path: str, related_paths: tuple[str, ...], detail: str
    ) -> KnowledgeCandidate:
        nonlocal constructed
        constructed += 1
        assert constructed <= 10
        return original(severity, kind, path, related_paths, detail)

    monkeypatch.setattr(candidate_scan, "KnowledgeCandidate", bounded_candidate)
    result = check_knowledge_health(vault, NOW)

    assert result.candidate_count == 1_124_250
    assert result.returned_count == constructed == 10


def test_payload_bounds_candidate_detail_and_related_paths() -> None:
    candidate = KnowledgeCandidate(
        2,
        "duplicate-title",
        "p" * 1_000,
        tuple("x" * 400 for _ in range(20)),
        "d" * 1_000,
    )
    result = KnowledgeHealthResult("ok", 0, 0, 1, 1, False, (candidate,))

    payload = knowledge_health_payload(result)
    bounded = payload["candidates"][0]

    assert len(bounded["path"]) <= 240
    assert len(bounded["detail"]) <= 160
    assert len(bounded["related_paths"]) <= 3
    assert all(len(path) <= 240 for path in bounded["related_paths"])
