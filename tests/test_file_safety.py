from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from obsidian_ingest import file_safety
from obsidian_ingest.errors import SourceChangedError
from obsidian_ingest.file_safety import (
    cleanup_expired,
    destination_directory,
    move_no_overwrite,
    publish,
)
from obsidian_ingest.pipeline import process_stable_sources
from tests.helpers import StubClassifier, config_for, write_stable_source


def test_rejects_symlink_destination_inside_vault(tmp_path: Path) -> None:
    config = config_for(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (config.vault / "AI 도구").parent.mkdir(parents=True)
    (config.vault / "AI 도구").symlink_to(outside, target_is_directory=True)

    assert destination_directory(config, "AI 도구") is None


def test_keeps_source_when_it_changes_during_no_overwrite_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.md"
    destination = tmp_path / "archive.md"
    source.write_text("원본", encoding="utf-8")
    original_link = file_safety.os.link

    def mutate_after_link(source_path: Path, destination_path: Path, **kwargs: int | bool) -> None:
        original_link(source_path, destination_path, **kwargs)
        source_path.write_text("변경됨", encoding="utf-8")

    monkeypatch.setattr(file_safety.os, "link", mutate_after_link)

    with pytest.raises(SourceChangedError):
        move_no_overwrite(source, destination)

    assert source.read_text(encoding="utf-8") == "변경됨"
    assert not destination.exists()


def test_cleanup_failure_keeps_archive_and_does_not_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    config.archive_dir.mkdir(parents=True, exist_ok=True)
    archived = config.archive_dir / "old.md"
    archived.write_text("old", encoding="utf-8")
    timestamp = (now - timedelta(days=31)).timestamp()
    os.utime(archived, (timestamp, timestamp))

    def fail_move(source: Path, destination: Path) -> None:
        raise OSError("busy")

    monkeypatch.setattr(file_safety, "move_no_overwrite", fail_move)

    assert cleanup_expired(config, now, tmp_path / "Trash") == ()
    assert archived.is_file()


def test_never_overwrites_a_note_created_while_a_publish_is_in_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = tmp_path / "staged.md"
    destination_dir = tmp_path / "AI 도구"
    staged.write_text("자동 노트", encoding="utf-8")
    destination_dir.mkdir()
    original_link = file_safety.os.link
    calls = 0

    def collide_once(source: Path, destination: Path, **kwargs: int | bool) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            (destination_dir / destination).write_text("사용자 노트", encoding="utf-8")
            raise FileExistsError(destination)
        original_link(source, destination, **kwargs)

    monkeypatch.setattr(file_safety.os, "link", collide_once)

    published = publish(staged, destination_dir, "같은 제목")

    assert published.name == "같은 제목-2.md"
    assert (destination_dir / "같은 제목.md").read_text(encoding="utf-8") == "사용자 노트"
    assert published.read_text(encoding="utf-8") == "자동 노트"
    assert not staged.exists()


def test_rejects_symlinked_state_directory_before_processing(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    config.vault.mkdir()
    config.state_dir.symlink_to(outside, target_is_directory=True)
    source = write_stable_source(config, "source.md", "내용", now)

    assert process_stable_sources(config, StubClassifier([]), now) == ()
    assert source.is_file()
    assert not list(outside.iterdir())


def test_moves_expired_archive_to_configured_trash_without_permanent_delete(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    config.archive_dir.mkdir(parents=True, exist_ok=True)
    archived = config.archive_dir / "old.md"
    archived.write_text("old", encoding="utf-8")
    timestamp = (now - timedelta(days=31)).timestamp()
    os.utime(archived, (timestamp, timestamp))
    trash = tmp_path / "Trash"

    moved = cleanup_expired(config, now, trash)

    assert moved == (trash / "old.md",)
    assert not archived.exists()
    assert (trash / "old.md").read_text(encoding="utf-8") == "old"


def test_moves_expired_non_markdown_archive_to_trash(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    config.archive_dir.mkdir(parents=True, exist_ok=True)
    archived = config.archive_dir / "old.pdf"
    archived.write_bytes(b"%PDF")
    timestamp = (now - timedelta(days=31)).timestamp()
    os.utime(archived, (timestamp, timestamp))
    trash = tmp_path / "Trash"

    moved = cleanup_expired(config, now, trash)

    assert moved == (trash / "old.pdf",)
    assert (trash / "old.pdf").read_bytes() == b"%PDF"
