# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import assert_never

from obsidian_ingest import launch_agent
from obsidian_ingest.audit import cleanup_audit_logs
from obsidian_ingest.audit_cli import run_audit_command
from obsidian_ingest.capture_audit import raw_outcome_audits
from obsidian_ingest.capture_cli import capture_postflight_payloads, verify_capture
from obsidian_ingest.cli_parser import (
    DEFAULT_CODEX as DEFAULT_CODEX,
)
from obsidian_ingest.cli_parser import (
    DEFAULT_TRASH,
    PlistCommand,
    build_parser,
)
from obsidian_ingest.cli_parser import (
    DEFAULT_UV as DEFAULT_UV,
)
from obsidian_ingest.cli_payloads import outcome_payload, sync_payload
from obsidian_ingest.codex import CodexClassifier, CodexConfig
from obsidian_ingest.development_migration import (
    apply_development_project_migration,
    plan_development_project_migration,
    report_payload,
    write_migration_report,
)
from obsidian_ingest.indexing import check_index, rebuild_index, sync_index
from obsidian_ingest.knowledge_health import check_knowledge_health, knowledge_health_payload
from obsidian_ingest.models import CaptureOrigin, IngestConfig
from obsidian_ingest.operational_logs import maintain_operational_logs
from obsidian_ingest.pipeline import (
    cleanup_expired,
    has_unseen_sources,
    process_stable_sources,
)
from obsidian_ingest.query_cli import check_payload, run_retrieve, run_search
from obsidian_ingest.watcher_cli import print_no_changes, run_watch

VALIDATOR = Path(__file__).resolve().parent / "scripts" / "validate_knowledge_note.py"


def _config(vault: Path) -> IngestConfig:
    return IngestConfig(vault.resolve(), VALIDATOR, 60, 30)


@contextmanager
def _write_lock(config: IngestConfig) -> Generator[bool]:
    launch_agent.prepare_state_directory(config.vault)
    descriptor = os.open(
        config.state_dir / "scan.lock",
        os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
    )
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _process(arguments: argparse.Namespace, daily: bool, only_new: bool = False) -> int:
    config = _config(arguments.vault)
    now = datetime.now(UTC)
    with _write_lock(config) as acquired:
        if not acquired:
            print(json.dumps({"status": "already_running"}, ensure_ascii=False))
            return 0
        if only_new and not has_unseen_sources(config):
            print_no_changes()
            return 0
        before = sync_index(config, now)
        classifier = CodexClassifier(
            CodexConfig(arguments.codex_bin, Path(__file__).parent, config.state_dir)
        )
        outcomes = process_stable_sources(config, classifier, now)
        published = tuple(item.published for item in outcomes if item.published is not None)
        postflights = capture_postflight_payloads(
            config, published, CaptureOrigin.DIRECT_INBOX, now
        )
        outcome_audits = raw_outcome_audits(config, outcomes, postflights, now)
        moved = cleanup_expired(config, now, DEFAULT_TRASH) if arguments.cleanup_expired else ()
        audit_logs_removed = cleanup_audit_logs(config.vault, now) if daily else ()
        operational = maintain_operational_logs(config.vault, now) if daily else None
        quick_check = check_index(config) if daily and now.weekday() == 6 else None
    print(
        json.dumps(
            {
                "status": "ok",
                "index": sync_payload(before),
                "postflights": postflights,
                "outcomes": [
                    outcome_payload(item, audit)
                    for item, audit in zip(outcomes, outcome_audits, strict=True)
                ],
                "model_calls": classifier.call_count,
                "trashed": [str(item) for item in moved],
                "audit_logs_removed": [str(item) for item in audit_logs_removed],
                "operational_logs_rotated": (
                    [str(item) for item in operational.rotated] if operational is not None else []
                ),
                "operational_logs_removed": (
                    [str(item) for item in operational.removed] if operational is not None else []
                ),
                "quick_check": check_payload(quick_check) if quick_check is not None else None,
            },
            ensure_ascii=False,
        )
    )
    return 0


def _sync(arguments: argparse.Namespace) -> int:
    config = _config(arguments.vault)
    path = arguments.path.resolve() if arguments.path is not None else None
    with _write_lock(config) as acquired:
        if not acquired:
            print(json.dumps({"status": "already_running"}, ensure_ascii=False))
            return 0
        result = sync_index(config, datetime.now(UTC), path)
    print(json.dumps({"status": "ok", "index": sync_payload(result)}, ensure_ascii=False))
    return 0


def _render_plist(arguments: argparse.Namespace) -> int:
    script = Path(__file__).resolve()
    uv = arguments.uv
    if not uv.is_absolute():
        resolved = shutil.which(str(uv))
        if resolved is None:
            raise SystemExit("uv 실행 파일을 찾을 수 없습니다. --uv에 절대 경로를 지정하세요.")
        uv = Path(resolved)
    vault = arguments.vault.resolve()
    command = PlistCommand(arguments.command)
    match command:
        case PlistCommand.HEALTH:
            renderer = launch_agent.render_health_launch_agent
        case PlistCommand.WATCH:
            renderer = launch_agent.render_watch_launch_agent
        case PlistCommand.DAILY:
            renderer = launch_agent.render_launch_agent
        case _ if command:
            assert_never(command)
    if command is not PlistCommand.DAILY:
        try:
            launch_agent.prepare_health_log_directory(vault)
        except launch_agent.HealthLogPathError:
            raise SystemExit("health log directory is unsafe") from None
    print(renderer(script, vault, script.parent, uv, arguments.home))
    return 0


def _maintain_logs(arguments: argparse.Namespace) -> int:
    result = maintain_operational_logs(arguments.vault.resolve(), datetime.now(UTC))
    print(
        json.dumps(
            {
                "status": "ok",
                "model_calls": 0,
                "rotated": [str(item) for item in result.rotated],
                "removed": [str(item) for item in result.removed],
            },
            ensure_ascii=False,
        )
    )
    return 0


def _migrate_development_projects(arguments: argparse.Namespace) -> int:
    config = _config(arguments.vault)
    now = datetime.now(UTC)
    with _write_lock(config) as acquired:
        if not acquired:
            print(json.dumps({"status": "already_running"}, ensure_ascii=False))
            return 0
        report = (
            apply_development_project_migration(config.vault, now)
            if arguments.apply
            else plan_development_project_migration(config.vault)
        )
        report_path = write_migration_report(config.vault, report)
        index = sync_index(config, now) if arguments.apply else None
    print(
        json.dumps(
            {
                "status": "ok",
                "report_path": str(report_path),
                "migration": report_payload(report),
                "index": sync_payload(index) if index is not None else None,
            },
            ensure_ascii=False,
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if arguments.command == "scan":
        return _process(arguments, False)
    if arguments.command == "daily":
        return _process(arguments, True)
    if arguments.command == "watch":
        config = _config(arguments.vault)
        if config.state_dir.exists():
            maintain_operational_logs(config.vault, datetime.now(UTC))
        return run_watch(
            config,
            arguments.debounce_seconds,
            lambda: _process(arguments, False, only_new=True),
        )
    if arguments.command == "sync-index":
        return _sync(arguments)
    if arguments.command == "verify-capture":
        return verify_capture(
            _config(arguments.vault),
            arguments.path,
            arguments.capture_origin,
            datetime.now(UTC),
            arguments.action,
        )
    if arguments.command == "search":
        return run_search(arguments, _config(arguments.vault), datetime.now(UTC))
    if arguments.command == "retrieve":
        return run_retrieve(arguments, _config(arguments.vault))
    if arguments.command == "index-check":
        print(
            json.dumps(
                check_payload(check_index(_config(arguments.vault), arguments.full)),
                ensure_ascii=False,
            )
        )
        return 0
    if arguments.command == "knowledge-check":
        config = _config(arguments.vault)
        if config.state_dir.exists():
            maintain_operational_logs(config.vault, datetime.now(UTC))
        result = check_knowledge_health(arguments.vault.resolve(), datetime.now(UTC))
        print(json.dumps(knowledge_health_payload(result), ensure_ascii=False))
        return 0
    if arguments.command == "maintain-logs":
        return _maintain_logs(arguments)
    if arguments.command == "index-rebuild":
        config = _config(arguments.vault)
        with _write_lock(config) as acquired:
            if not acquired:
                print(json.dumps({"status": "already_running"}, ensure_ascii=False))
                return 0
            result = rebuild_index(config, datetime.now(UTC))
        print(json.dumps({"status": "ok", "index": sync_payload(result)}, ensure_ascii=False))
        return 0
    if arguments.command == "cleanup":
        moved = cleanup_expired(_config(arguments.vault), datetime.now(UTC), arguments.trash)
        print(json.dumps({"trashed": [str(item) for item in moved]}, ensure_ascii=False))
        return 0
    if arguments.command == "migrate-development-projects":
        return _migrate_development_projects(arguments)
    if arguments.command in {"audit-access", "audit-change", "audit-error"}:
        return run_audit_command(arguments)
    return _render_plist(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
