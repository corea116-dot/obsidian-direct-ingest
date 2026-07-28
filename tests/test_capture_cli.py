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


def test_verify_capture_outputs_the_stable_postflight_schema(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    # Given
    vault = tmp_path / "vault"
    note = vault / "AI 도구" / "direct.md"
    note.parent.mkdir(parents=True)
    note.write_text(VALID_AI_NOTE, encoding="utf-8")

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
        ]
    )

    # Then
    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report == {
        "path": str(note.resolve()),
        "capture_origin": "trusted-conversation",
        "state": "searchable",
        "issue_codes": [],
        "future_query": "Markdown 자료를 자동 정리할 때 자동화 AI automation Codex",
        "rank": 1,
        "top_paths": ["AI 도구/direct.md"],
        "index_error_count": 0,
        "pending_recorded": False,
        "audit_status": "recorded",
        "audit_pending": False,
        "audit_log_path": ".obsidian-ingest/logs/changes-2026-07.jsonl",
    }


def test_scan_reports_the_same_postflight_schema_for_each_published_note(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    vault = tmp_path / "vault"
    source = vault / "수신함" / "직접 추가" / "raw.md"
    source.parent.mkdir(parents=True)
    source.write_text("https://example.com/ai-tool", encoding="utf-8")
    timestamp = (datetime.now(UTC) - timedelta(seconds=301)).timestamp()
    os.utime(source, (timestamp, timestamp))

    class LocalClassifier:
        call_count = 0

        def __init__(self, _config) -> None:
            pass

        def classify(self, _source, _reasoning_effort, _context):
            self.call_count += 1
            return Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "local")

    monkeypatch.setattr("ingest.CodexClassifier", LocalClassifier)

    # When
    exit_code = main(["scan", "--vault", str(vault)])

    # Then
    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["outcomes"][0]["status"] == "promoted"
    assert report["postflights"] == [
        {
            "path": str((vault / "AI 도구" / "테스트 AI 도구 자동 분류.md").resolve()),
            "capture_origin": "direct-inbox",
            "state": "searchable",
            "issue_codes": [],
            "future_query": "Markdown 자료를 자동 정리할 때 자동화 AI automation Codex",
            "rank": 1,
            "top_paths": ["AI 도구/테스트 AI 도구 자동 분류.md"],
            "index_error_count": 0,
            "pending_recorded": False,
            "audit_status": "recorded",
            "audit_pending": False,
            "audit_log_path": ".obsidian-ingest/logs/changes-2026-07.jsonl",
        }
    ]
