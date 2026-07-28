from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import CaptureFixture

from ingest import main
from obsidian_ingest.models import Classification, Confidence
from tests.helpers import VALID_AI_NOTE


def _write_note(vault: Path) -> Path:
    note = vault / "AI 도구" / "direct.md"
    note.parent.mkdir(parents=True)
    note.write_text(VALID_AI_NOTE, encoding="utf-8")
    return note


def test_audit_failure_reports_pending_without_removing_saved_note(
    tmp_path: Path,
    capsys: CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = _write_note(vault)
    outside = tmp_path / "outside"
    outside.mkdir()
    state = vault / ".obsidian-ingest"
    state.mkdir()
    (state / "logs").symlink_to(outside, target_is_directory=True)

    # When
    assert (
        main(
            [
                "verify-capture",
                "--vault",
                str(vault),
                "--path",
                str(note.resolve()),
                "--action",
                "create",
            ]
        )
        == 0
    )

    # Then
    payload = json.loads(capsys.readouterr().out)
    assert payload["state"] == "searchable"
    assert payload["audit_status"] == "pending"
    assert payload["audit_pending"] is True
    assert note.is_file()
    assert list(outside.iterdir()) == []


def test_raw_audit_failure_preserves_archive_and_publication(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    vault = tmp_path / "vault"
    source = vault / "수신함" / "직접 추가" / "raw.md"
    source.parent.mkdir(parents=True)
    source.write_text("https://example.com/raw-audit-failure", encoding="utf-8")
    old = (datetime.now(UTC) - timedelta(seconds=301)).timestamp()
    os.utime(source, (old, old))
    outside = tmp_path / "outside"
    outside.mkdir()
    state = vault / ".obsidian-ingest"
    state.mkdir()
    (state / "logs").symlink_to(outside, target_is_directory=True)

    class LocalClassifier:
        call_count = 0

        def __init__(self, _config) -> None:
            pass

        def classify(self, _source, _reasoning_effort, _context):
            self.call_count += 1
            return Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "local")

    monkeypatch.setattr("ingest.CodexClassifier", LocalClassifier)

    # When
    assert main(["scan", "--vault", str(vault)]) == 0

    # Then
    payload = json.loads(capsys.readouterr().out)
    published = Path(payload["outcomes"][0]["published"])
    assert payload["postflights"][0]["state"] == "searchable"
    assert payload["postflights"][0]["audit_pending"] is True
    assert payload["outcomes"][0]["audit_pending"] is True
    assert published.is_file()
    assert not source.exists()
    assert len(tuple((state / "archive").iterdir())) == 1
    assert list(outside.iterdir()) == []
