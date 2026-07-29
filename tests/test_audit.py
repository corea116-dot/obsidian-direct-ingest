from __future__ import annotations

import json
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from ingest import main
from obsidian_ingest import audit


def test_audit_access_cli_writes_sanitized_private_jsonl(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    vault.mkdir()

    # When
    exit_code = main(
        [
            "audit-access",
            "--vault",
            str(vault),
            "--session-id",
            "session-1",
            "--query",
            "token=super-secret\n옵시디언 운영",
            "--candidates",
            "3",
            "--selected",
            "지식 시스템/운영 결정.md",
            "--duration-ms",
            "120",
        ]
    )

    # Then
    assert exit_code == 0
    report = json.loads(capsys.readouterr().out)
    log_path = vault / report["log_path"]
    event = json.loads(log_path.read_text(encoding="utf-8"))

    assert event["event"] == "ai.access"
    assert event["query_summary"] == "token=[REDACTED] 옵시디언 운영"
    assert event["selected_paths"] == ["지식 시스템/운영 결정.md"]
    assert "super-secret" not in log_path.read_text(encoding="utf-8")
    assert stat.S_IMODE(log_path.stat().st_mode) == 0o600


def test_change_and_error_commands_use_separate_detailed_streams(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    vault.mkdir()

    # When
    change_code = main(
        [
            "audit-change",
            "--vault",
            str(vault),
            "--session-id",
            "session-2",
            "--action",
            "move",
            "--target",
            "지식 시스템/운영 결정.md",
            "--reason",
            "분류 규칙 교정",
            "--before-hash",
            "before",
            "--after-hash",
            "after",
        ]
    )
    change_report = json.loads(capsys.readouterr().out)
    error_code = main(
        [
            "audit-error",
            "--vault",
            str(vault),
            "--session-id",
            "session-2",
            "--operation",
            "update",
            "--target",
            "지식 시스템/운영 결정.md",
            "--reason",
            "token=private-value 기록 실패",
            "--retry-planned",
        ]
    )
    error_report = json.loads(capsys.readouterr().out)

    # Then
    assert change_code == 0
    assert error_code == 0
    change = json.loads((vault / change_report["log_path"]).read_text(encoding="utf-8"))
    error = json.loads((vault / error_report["log_path"]).read_text(encoding="utf-8"))
    assert change["event"] == "note.change"
    assert change["action"] == "move"
    assert change["before_hash"] == "before"
    assert change["after_hash"] == "after"
    assert error["event"] == "ai.error"
    assert error["retry_planned"] is True
    assert "private-value" not in json.dumps(error, ensure_ascii=False)


def test_routing_change_log_records_registry_decision_fields(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()

    assert (
        main(
            [
                "audit-change",
                "--vault",
                str(vault),
                "--action",
                "route",
                "--target",
                "수신함/직접 추가/opencodex.md",
                "--reason",
                "external-tool-routes-to-development-tools",
                "--registry-match",
                "false",
                "--routing-rule",
                "external-tool",
                "--requested-destination",
                "개발/프로젝트",
                "--final-destination",
                "개발/도구",
            ]
        )
        == 0
    )

    report = json.loads(capsys.readouterr().out)
    event = json.loads((vault / report["log_path"]).read_text(encoding="utf-8"))

    assert event["registry_match"] is False
    assert event["routing_rule"] == "external-tool"
    assert event["requested_destination"] == "개발/프로젝트"
    assert event["final_destination"] == "개발/도구"


def test_routing_change_command_requires_all_routing_fields(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()

    exit_code = main(
        [
            "audit-change",
            "--vault",
            str(vault),
            "--action",
            "route",
            "--target",
            "수신함/직접 추가/opencodex.md",
            "--reason",
            "external-tool-routes-to-development-tools",
            "--registry-match",
            "false",
            "--routing-rule",
            "  ",
            "--requested-destination",
            "\t",
            "--final-destination",
            " ",
        ]
    )

    assert exit_code == 2
    error = json.loads(capsys.readouterr().err)
    assert error["issue"] == "route-fields-required"
    assert set(error["missing"]) == {
        "routing_rule",
        "requested_destination",
        "final_destination",
    }
    assert not (vault / ".obsidian-ingest" / "logs").exists()


def test_audit_rejects_incomplete_internal_routing_event(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    event = audit.ChangeEvent(
        datetime(2026, 7, 29, tzinfo=UTC),
        "",
        "route",
        "수신함/직접 추가/opencodex.md",
        "external-tool-routes-to-development-tools",
        "",
        "",
        registry_match=False,
        routing_rule=" ",
        requested_destination="\t",
        final_destination=" ",
    )

    with pytest.raises(audit.AuditValueError):
        audit.append_change_event(vault, event)

    wrong_registry_type = audit.ChangeEvent(
        datetime(2026, 7, 29, tzinfo=UTC),
        "",
        "route",
        "수신함/직접 추가/opencodex.md",
        "external-tool-routes-to-development-tools",
        "",
        "",
        registry_match=cast(bool, "false"),
        routing_rule="external-tool",
        requested_destination="개발/프로젝트",
        final_destination="개발/도구",
    )

    with pytest.raises(audit.AuditValueError):
        audit.append_change_event(vault, wrong_registry_type)


def test_cleanup_uses_stream_specific_retention_and_ignores_symlinks(
    tmp_path: Path,
) -> None:
    # Given
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    for name in (
        "access-2026-05.jsonl",
        "access-2026-06.jsonl",
        "errors-2026-03.jsonl",
        "errors-2026-04.jsonl",
        "changes-2025-06.jsonl",
        "changes-2025-07.jsonl",
        "watcher.out.log",
    ):
        (logs / name).write_text("{}\n", encoding="utf-8")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("keep\n", encoding="utf-8")
    symlink = logs / "access-2020-01.jsonl"
    symlink.symlink_to(outside)

    # When
    removed = audit.cleanup_audit_logs(vault, datetime(2026, 7, 27, tzinfo=UTC))

    # Then
    assert set(removed) == {
        Path(".obsidian-ingest/logs/access-2026-05.jsonl"),
        Path(".obsidian-ingest/logs/errors-2026-03.jsonl"),
        Path(".obsidian-ingest/logs/changes-2025-06.jsonl"),
    }
    assert (logs / "access-2026-06.jsonl").exists()
    assert (logs / "errors-2026-04.jsonl").exists()
    assert (logs / "changes-2025-07.jsonl").exists()
    assert (logs / "watcher.out.log").exists()
    assert symlink.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_append_rejects_symlinked_audit_file(tmp_path: Path) -> None:
    # Given
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    outside = tmp_path / "outside.jsonl"
    outside.write_text("keep\n", encoding="utf-8")
    (logs / "access-2026-07.jsonl").symlink_to(outside)
    event = audit.AccessEvent(
        occurred_at=datetime(2026, 7, 27, tzinfo=UTC),
        session_id="session-3",
        query_summary="검색",
        candidate_count=0,
        selected_paths=(),
        duration_ms=0,
        fallback_used=False,
    )

    # When / Then
    with pytest.raises(audit.AuditPathError):
        audit.append_access_event(vault, event)
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_search_remains_read_only_and_does_not_create_audit_logs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    vault.mkdir()
    assert main(["sync-index", "--vault", str(vault)]) == 0
    capsys.readouterr()

    # When
    assert main(["search", "--vault", str(vault), "옵시디언"]) == 0
    capsys.readouterr()

    # Then
    assert not (vault / ".obsidian-ingest" / "logs").exists()


def test_daily_run_cleans_expired_audit_logs_without_model_calls(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    expired = logs / "access-2020-01.jsonl"
    expired.write_text("{}\n", encoding="utf-8")

    # When
    assert main(["daily", "--vault", str(vault)]) == 0
    report = json.loads(capsys.readouterr().out)

    # Then
    assert report["model_calls"] == 0
    assert report["audit_logs_removed"] == [
        ".obsidian-ingest/logs/access-2020-01.jsonl"
    ]
    assert not expired.exists()
