from __future__ import annotations

import json
import os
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


def test_render_plist_resolves_the_default_uv_from_path(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved_uv = tmp_path / "bin" / "uv"
    monkeypatch.setattr("ingest.shutil.which", lambda _: str(resolved_uv))

    exit_code = main(
        [
            "render-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )

    plist = capsys.readouterr().out
    assert exit_code == 0
    assert f"<string>{resolved_uv}</string>" in plist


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


def test_render_health_plist_resolves_uv_without_changing_daily_command(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved_uv = tmp_path / "bin" / "uv"
    monkeypatch.setattr("ingest.shutil.which", lambda _: str(resolved_uv))

    health_exit = main(
        [
            "render-health-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )
    health_plist = capsys.readouterr().out
    daily_exit = main(
        [
            "render-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )
    daily_plist = capsys.readouterr().out

    assert health_exit == daily_exit == 0
    assert f"<string>{resolved_uv}</string>" in health_plist
    assert "<string>knowledge-check</string>" in health_plist
    assert "<string>daily</string>" in daily_plist
    assert "knowledge-check" not in daily_plist


def test_render_health_plist_prepares_only_safe_log_directory(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "fresh-vault"

    exit_code = main(
        ["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"]
    )

    assert exit_code == 0
    assert (vault / ".obsidian-ingest" / "logs").is_dir()
    assert list(vault.rglob("*.md")) == []
    assert not (vault / ".obsidian-ingest" / "state.sqlite3").exists()
    _ = capsys.readouterr()


def test_render_health_plist_rejects_state_directory_symlink(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    external = tmp_path / "external"
    external.mkdir()
    vault.mkdir()
    (vault / ".obsidian-ingest").symlink_to(external, target_is_directory=True)

    with pytest.raises(SystemExit):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])

    assert not (external / "logs").exists()


@pytest.mark.parametrize("file_kind", ["state", "logs"])
def test_render_health_plist_rejects_regular_file_log_components(
    tmp_path: Path, file_kind: str
) -> None:
    # Given
    vault = tmp_path / "vault"
    vault.mkdir()
    state = vault / ".obsidian-ingest"
    if file_kind == "state":
        state.write_text("not a directory", encoding="utf-8")
    else:
        state.mkdir()
        (state / "logs").write_text("not a directory", encoding="utf-8")

    # When / Then
    with pytest.raises(SystemExit, match="health log directory is unsafe"):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])


def test_render_health_plist_rejects_state_symlink_swap_without_external_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    vault = tmp_path / "vault"
    external = tmp_path / "external"
    external.mkdir()
    original_open = os.open
    swapped = False

    def swap_before_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        state = vault / ".obsidian-ingest"
        if path == ".obsidian-ingest" and dir_fd is not None and state.is_dir() and not swapped:
            state.rename(vault / ".state-held")
            state.symlink_to(external, target_is_directory=True)
            swapped = True
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", swap_before_open)

    # When / Then
    with pytest.raises(SystemExit, match="health log directory is unsafe"):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])
    assert not (external / "logs").exists()


def test_daily_plist_renderer_keeps_the_vault_untouched(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "daily-vault"

    exit_code = main(["render-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])

    assert exit_code == 0
    assert not vault.exists()
    assert "<string>daily</string>" in capsys.readouterr().out
