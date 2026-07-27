from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

import obsidian_ingest.search_fallback as fallback
from obsidian_ingest.search import search_notes
from tests.test_search_index import _config

NOW = datetime(2026, 7, 26, tzinfo=UTC)


def _markdown(path: Path, title: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {title}\n", encoding="utf-8")


def test_fallback_accepts_absolute_and_relative_vault_files_with_relative_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    config = _config(tmp_path)
    absolute = config.vault / "자료" / "absolute.md"
    relative = Path("자료/relative.md")
    _markdown(absolute, "Absolute")
    _markdown(config.vault / relative, "Relative")
    monkeypatch.setattr(fallback, "_stream_paths", lambda _command: (absolute, relative))

    # When
    result = search_notes(config, "missing index", NOW)

    # Then
    assert {card.note_path for card in result.cards} == {
        "자료/absolute.md",
        "자료/relative.md",
    }
    assert all(not Path(card.note_path).is_absolute() for card in result.cards)


def test_fallback_rejects_external_and_symlinked_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    config = _config(tmp_path)
    external = tmp_path / "external.md"
    symlink = config.vault / "linked.md"
    _markdown(external, "External Secret")
    config.vault.mkdir(parents=True)
    symlink.symlink_to(external)
    monkeypatch.setattr(
        fallback,
        "_stream_paths",
        lambda _command: (external, Path("../external.md"), Path("linked.md")),
    )

    # When
    result = search_notes(config, "missing index", NOW)

    # Then
    assert result.cards == ()
    assert result.candidate_count == 0


def test_fallback_caps_note_bytes_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Given
    config = _config(tmp_path)
    note = config.vault / "large.md"
    _markdown(note, "Large")
    note.write_bytes(note.read_bytes() + b"x" * (fallback.MAX_NOTE_BYTES * 2))
    monkeypatch.setattr(fallback, "_stream_paths", lambda _command: (note,))
    original_read = os.read
    requested: list[int] = []

    def tracked_read(descriptor: int, size: int) -> bytes:
        requested.append(size)
        return original_read(descriptor, size)

    monkeypatch.setattr(fallback.os, "read", tracked_read)

    # When
    result = search_notes(config, "missing index", NOW)

    # Then
    assert result.candidate_count == 1
    assert requested == [fallback.MAX_NOTE_BYTES]
