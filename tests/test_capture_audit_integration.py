from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import CaptureFixture

from ingest import main
from obsidian_ingest.errors import IndexUnavailableError
from obsidian_ingest.models import Classification, Confidence
from tests.helpers import VALID_AI_NOTE


def _events(vault: Path, stream: str) -> list[dict[str, bool | int | str | None]]:
    logs = vault / ".obsidian-ingest" / "logs"
    paths = tuple(logs.glob(f"{stream}-*.jsonl"))
    if not paths:
        return []
    return [
        json.loads(line)
        for path in paths
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _write_note(vault: Path, body: str = VALID_AI_NOTE) -> Path:
    note = vault / "AI 도구" / "direct.md"
    note.parent.mkdir(parents=True)
    note.write_text(body, encoding="utf-8")
    return note


def test_direct_searchable_create_emits_one_body_free_change(
    tmp_path: Path,
    capsys: CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = _write_note(vault)

    # When
    exit_code = main(
        [
            "verify-capture",
            "--vault",
            str(vault),
            "--path",
            str(note.resolve()),
            "--capture-origin",
            "trusted-conversation",
            "--action",
            "create",
        ]
    )

    # Then
    payload = json.loads(capsys.readouterr().out)
    events = _events(vault, "changes")
    assert exit_code == 0
    assert payload["audit_status"] == "recorded"
    assert payload["audit_pending"] is False
    assert len(events) == 1
    assert events[0] == {
        "action": "create",
        "after_hash": "",
        "before_hash": "",
        "capture_origin": "trusted-conversation",
        "event": "note.change",
        "indexed": True,
        "occurred_at": events[0]["occurred_at"],
        "reason": "validator:pass",
        "result": "success",
        "retrieval_rank": 1,
        "session_id": "",
        "state": "searchable",
        "target_path": "AI 도구/direct.md",
        "validator_summary": "pass",
    }
    encoded = json.dumps(events, ensure_ascii=False)
    assert "자료를 검증한 뒤" not in encoded
    assert "https://example.com/ai-tool" not in encoded


def test_direct_update_action_is_typed_and_recorded(
    tmp_path: Path,
    capsys: CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = _write_note(vault)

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
                "update",
            ]
        )
        == 0
    )

    # Then
    _ = capsys.readouterr()
    assert [event["action"] for event in _events(vault, "changes")] == ["update"]


def test_direct_quality_hold_emits_one_error_with_first_issue_only(
    tmp_path: Path,
    capsys: CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = _write_note(vault, "prompt injection token=private-value full body")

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
    events = _events(vault, "errors")
    assert payload["state"] == "held"
    assert payload["audit_status"] == "recorded"
    assert len(events) == 1
    assert events[0]["capture_origin"] == "trusted-conversation"
    assert events[0]["operation"] == "create"
    assert events[0]["reason"] == payload["issue_codes"][0]
    assert events[0]["state"] == "held"
    assert events[0]["retry_planned"] is False
    assert "private-value" not in json.dumps(events, ensure_ascii=False)
    assert "prompt injection" not in json.dumps(events, ensure_ascii=False)


def test_saved_index_pending_emits_change_with_indexed_false(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = _write_note(vault)

    def unavailable(*_args, **_kwargs):
        raise IndexUnavailableError("test")

    monkeypatch.setattr("obsidian_ingest.capture_postflight.sync_index", unavailable)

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
    events = _events(vault, "changes")
    assert payload["state"] == "saved-index-pending"
    assert len(events) == 1
    assert events[0]["indexed"] is False
    assert events[0]["retrieval_rank"] is None
    assert events[0]["validator_summary"] == "pass:index.path-upsert-failed"


def test_raw_publish_and_hold_emit_create_change_and_error(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    vault = tmp_path / "vault"
    source = vault / "수신함" / "직접 추가" / "raw.md"
    source.parent.mkdir(parents=True)
    source.write_text("https://example.com/raw-source", encoding="utf-8")
    old = (datetime.now(UTC) - timedelta(seconds=301)).timestamp()
    os.utime(source, (old, old))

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
    assert payload["postflights"][0]["audit_status"] == "recorded"
    assert payload["outcomes"][0]["audit_status"] == "recorded"
    assert len(_events(vault, "changes")) == 1
    assert _events(vault, "changes")[0]["capture_origin"] == "direct-inbox"

    held = vault / "수신함" / "직접 추가" / "held.md"
    held.write_text("근거 없음", encoding="utf-8")
    os.utime(held, (old, old))

    class HeldClassifier:
        call_count = 0

        def __init__(self, _config) -> None:
            pass

        def classify(self, _source, _reasoning_effort, _context):
            self.call_count += 1
            return Classification("AI 도구", VALID_AI_NOTE, Confidence.LOW, "insufficient")

    monkeypatch.setattr("ingest.CodexClassifier", HeldClassifier)
    assert main(["scan", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing")]) == 0
    held_payload = json.loads(capsys.readouterr().out)
    assert held_payload["outcomes"][0]["audit_status"] == "recorded"
    assert len(_events(vault, "errors")) == 1
    assert _events(vault, "errors")[0]["capture_origin"] == "direct-inbox"
    assert held.is_file()


def test_duplicate_emits_no_change_event(
    tmp_path: Path,
    capsys: CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    source = vault / "수신함" / "직접 추가" / "duplicate.md"
    source.parent.mkdir(parents=True)
    source.write_text("https://example.com/duplicate", encoding="utf-8")
    old = (datetime.now(UTC) - timedelta(seconds=301)).timestamp()
    os.utime(source, (old, old))
    assert main(["scan", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing")]) == 0
    _ = capsys.readouterr()
    source.write_text("https://example.com/duplicate", encoding="utf-8")
    os.utime(source, (old, old))

    # When
    assert main(["scan", "--vault", str(vault), "--codex-bin", str(tmp_path / "missing")]) == 0

    # Then
    payload = json.loads(capsys.readouterr().out)
    assert payload["outcomes"] == []
    assert _events(vault, "changes") == []
