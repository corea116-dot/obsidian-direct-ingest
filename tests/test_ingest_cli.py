from __future__ import annotations

import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import CaptureFixture

from ingest import main


def test_scan_reports_a_held_source_when_codex_is_unavailable(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    """Given no executable Codex binary, when scanning, then the source remains held with no model fallback."""
    # Given
    vault = tmp_path / "vault"
    source = vault / "수신함" / "직접 추가" / "held.md"
    source.parent.mkdir(parents=True)
    source.write_text("분류할 메모", encoding="utf-8")
    templates = vault / "템플릿"
    templates.mkdir()
    (templates / "AI 콘텐츠 노트 템플릿.md").write_text("# AI 템플릿", encoding="utf-8")
    (templates / "일반 지식 노트 템플릿.md").write_text("# 일반 템플릿", encoding="utf-8")
    timestamp = (datetime.now(UTC) - timedelta(seconds=301)).timestamp()
    os.utime(source, (timestamp, timestamp))

    # When
    exit_code = main(
        ["scan", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing-codex")]
    )

    # Then
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert exit_code == 0
    assert report["outcomes"][0]["status"] == "held"
    assert "model-unavailable-or-failed" in report["outcomes"][0]["reason"]
    assert source.is_file()


def test_daily_updates_the_index_without_a_model_call_when_the_inbox_is_empty(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "vault"

    exit_code = main(["daily", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing")])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["status"] == "ok"
    assert report["outcomes"] == []
    assert report["model_calls"] == 0
    assert report["index"]["read_count"] == 0


def test_maintain_logs_reports_rotation_without_a_model_call(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    operational = logs / "watcher.out.log"
    operational.write_bytes(b"x" * (5 * 1024 * 1024 + 1))

    exit_code = main(["maintain-logs", "--vault", str(vault)])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report == {
        "status": "ok",
        "model_calls": 0,
        "rotated": [".obsidian-ingest/logs/watcher.out.log"],
        "removed": [],
    }
    assert operational.stat().st_size == 0
    assert stat.S_IMODE(operational.stat().st_mode) == 0o600


def test_sync_index_creates_private_database_and_lock(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "vault"

    assert main(["sync-index", "--vault", str(vault)]) == 0
    _ = capsys.readouterr()

    state = vault / ".obsidian-ingest"
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert stat.S_IMODE((state / "state.sqlite3").stat().st_mode) == 0o600
    assert stat.S_IMODE((state / "scan.lock").stat().st_mode) == 0o600


def test_watch_skips_empty_inbox_without_creating_an_index_or_model_call(
    tmp_path: Path, capsys: CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[int] = []
    monkeypatch.setattr(
        "obsidian_ingest.watcher_cli.wait_for_quiet",
        lambda _inbox, seconds: waits.append(seconds),
    )
    vault = tmp_path / "vault"

    exit_code = main(
        [
            "watch",
            "--vault",
            str(vault),
            "--codex-bin",
            str(tmp_path / "missing"),
            "--debounce-seconds",
            "90",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert waits == [90]
    assert report == {"status": "no_changes", "outcomes": [], "model_calls": 0}
    assert not (vault / ".obsidian-ingest").exists()


def test_watch_hardens_existing_launch_agent_log_before_empty_exit(
    tmp_path: Path, capsys: CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("obsidian_ingest.watcher_cli.wait_for_quiet", lambda *_: None)
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    current = logs / "event-watcher.out.log"
    current.write_text("", encoding="utf-8")
    current.chmod(0o644)

    assert main(["watch", "--vault", str(vault), "--debounce-seconds", "0"]) == 0
    _ = capsys.readouterr()

    assert stat.S_IMODE(current.stat().st_mode) == 0o600


def test_sync_index_path_and_search_use_the_existing_snapshot(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "vault"
    note = vault / "AI 도구" / "codex.md"
    note.parent.mkdir(parents=True)
    note.write_text(
        "---\nkeywords: [Codex, 자동화]\nstatus: adopted\nsource_verification: verified\n---\n\n"
        "# Codex 검색 색인\n\n## 지식 검색 카드\n\n- **한 줄 결론:** Codex 노트를 찾는다.\n",
        encoding="utf-8",
    )

    indexed = main(["sync-index", "--vault", str(vault), "--path", str(note)])
    index_report = json.loads(capsys.readouterr().out)
    searched = main(["search", "--vault", str(vault), "Codex"])
    search_report = json.loads(capsys.readouterr().out)

    assert indexed == 0
    assert index_report["index"]["indexed_count"] == 1
    assert searched == 0
    assert search_report["cards"][0]["title"] == "Codex 검색 색인"


def test_scan_cleans_archives_only_after_explicit_opt_in(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = tmp_path / "vault"
    archived = vault / ".obsidian-ingest" / "archive" / "old.md"
    archived.parent.mkdir(parents=True)
    archived.write_text("보존 원문", encoding="utf-8")
    old_timestamp = (datetime.now(UTC) - timedelta(days=31)).timestamp()
    os.utime(archived, (old_timestamp, old_timestamp))
    trash = tmp_path / "trash"
    monkeypatch.setattr("ingest.DEFAULT_TRASH", trash)

    main(["scan", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing")])
    _ = capsys.readouterr()

    assert archived.is_file()
    assert not trash.exists()

    main(
        [
            "scan",
            "--vault",
            str(vault),
            "--codex-bin",
            str(tmp_path / "missing"),
            "--cleanup-expired",
        ]
    )
    _ = capsys.readouterr()

    assert not archived.exists()
    assert (trash / "old.md").is_file()


def test_knowledge_check_outputs_the_bounded_read_only_schema(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "vault"

    exit_code = main(["knowledge-check", "--vault", str(vault)])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report == {
        "status": "index-unavailable",
        "model_calls": 0,
        "filesystem_reads": 0,
        "candidate_count": 0,
        "returned_count": 0,
        "truncated": False,
        "candidates": [],
    }
