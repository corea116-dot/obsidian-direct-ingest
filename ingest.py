# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
from __future__ import annotations

import argparse
import fcntl
import json
import shutil
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from obsidian_ingest import launch_agent
from obsidian_ingest.codex import CodexClassifier, CodexConfig
from obsidian_ingest.index_models import IndexCheckResult, IndexSyncResult
from obsidian_ingest.indexing import check_index, rebuild_index, sync_index
from obsidian_ingest.knowledge_health import check_knowledge_health, knowledge_health_payload
from obsidian_ingest.models import IngestConfig, ProcessOutcome
from obsidian_ingest.pipeline import cleanup_expired, process_stable_sources
from obsidian_ingest.search import retrieve_notes, routing_search, search_notes

DEFAULT_CODEX = Path("codex")
DEFAULT_UV = Path("uv")
DEFAULT_TRASH = Path.home() / ".Trash"
VALIDATOR = Path(__file__).resolve().parent / "scripts" / "validate_knowledge_note.py"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="obsidian-direct-ingest")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "daily"):
        command = subparsers.add_parser(name)
        command.add_argument("--vault", type=Path, required=True)
        command.add_argument("--codex-bin", type=Path, default=DEFAULT_CODEX)
        command.add_argument("--cleanup-expired", action="store_true")
    (sync := subparsers.add_parser("sync-index")).add_argument("--vault", type=Path, required=True)
    sync.add_argument("--path", type=Path)
    search = subparsers.add_parser("search")
    search.add_argument("--vault", type=Path, required=True)
    search.add_argument("--include-system", action="store_true")
    search.add_argument("--routing", action="store_true")
    search.add_argument("query")
    retrieve = subparsers.add_parser("retrieve")
    retrieve.add_argument("--vault", type=Path, required=True)
    retrieve.add_argument("--note-id", type=int, action="append", required=True)
    retrieve.add_argument("--used-chars", type=int, default=0)
    retrieve.add_argument("query")
    (check := subparsers.add_parser("index-check")).add_argument("--vault", type=Path, required=True)
    check.add_argument("--full", action="store_true")
    subparsers.add_parser("index-rebuild").add_argument("--vault", type=Path, required=True)
    subparsers.add_parser("knowledge-check").add_argument("--vault", type=Path, required=True)
    cleanup = subparsers.add_parser("cleanup")
    cleanup.add_argument("--vault", type=Path, required=True)
    cleanup.add_argument("--trash", type=Path, default=DEFAULT_TRASH)
    for name in ("render-plist", "render-health-plist"):
        plist = subparsers.add_parser(name)
        plist.add_argument("--vault", type=Path, required=True)
        plist.add_argument("--home", default=str(Path.home()))
        plist.add_argument("--uv", type=Path, default=DEFAULT_UV)
    return parser


def _config(vault: Path) -> IngestConfig:
    return IngestConfig(vault.resolve(), VALIDATOR, 60, 30)


def _outcome_payload(outcome: ProcessOutcome) -> dict[str, str | None]:
    return {
        "source": str(outcome.source),
        "status": outcome.status.value,
        "reason": outcome.reason,
        "published": str(outcome.published) if outcome.published else None,
    }


def _sync_payload(result: IndexSyncResult) -> dict[str, int | str]:
    return {
        "scanned_count": result.scanned_count,
        "read_count": result.read_count,
        "indexed_count": result.indexed_count,
        "removed_count": result.removed_count,
        "error_count": result.error_count,
        "last_synced_at": result.last_synced_at,
    }


@contextmanager
def _write_lock(config: IngestConfig) -> Generator[bool]:
    config.state_dir.mkdir(parents=True, exist_ok=True)
    with (config.state_dir / "scan.lock").open("w", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _process(arguments: argparse.Namespace, daily: bool) -> int:
    config = _config(arguments.vault)
    now = datetime.now(UTC)
    with _write_lock(config) as acquired:
        if not acquired:
            print(json.dumps({"status": "already_running"}, ensure_ascii=False))
            return 0
        before = sync_index(config, now)
        classifier = CodexClassifier(
            CodexConfig(arguments.codex_bin, Path(__file__).parent, config.state_dir)
        )
        outcomes = process_stable_sources(config, classifier, now)
        published = tuple(item.published for item in outcomes if item.published is not None)
        upserts = tuple(sync_index(config, now, path=item) for item in published)
        moved = cleanup_expired(config, now, DEFAULT_TRASH) if arguments.cleanup_expired else ()
        quick_check = check_index(config) if daily and now.weekday() == 6 else None
    print(
        json.dumps(
            {
                "status": "ok",
                "index": _sync_payload(before),
                "upserts": [_sync_payload(item) for item in upserts],
                "outcomes": [_outcome_payload(item) for item in outcomes],
                "model_calls": classifier.call_count,
                "trashed": [str(item) for item in moved],
                "quick_check": _check_payload(quick_check) if quick_check is not None else None,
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
    print(json.dumps({"status": "ok", "index": _sync_payload(result)}, ensure_ascii=False))
    return 0


def _search(arguments: argparse.Namespace) -> int:
    config = _config(arguments.vault)
    now = datetime.now(UTC)
    if arguments.routing:
        result = routing_search(config, arguments.query, now, arguments.include_system)
    else:
        result = search_notes(config, arguments.query, now, arguments.include_system)
    print(
        json.dumps(
            {
                "candidate_count": result.candidate_count,
                "chars_used": result.chars_used,
                "max_chars": result.max_chars,
                "index_last_synced_at": result.index_last_synced_at,
                "index_stale": result.index_stale,
                "fallback_used": result.fallback_used,
                "fallback_reason": result.fallback_reason,
                "cards": [
                    {
                        "note_id": item.note_id,
                        "title": item.title,
                        "note_path": item.note_path,
                        "domain": item.domain,
                        "status": item.status,
                        "source_verification": item.source_verification,
                        "summary": item.summary,
                        "search_card": item.search_card,
                        "score": item.score,
                        "chars_used": item.chars_used,
                    }
                    for item in result.cards
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0


def _retrieve(arguments: argparse.Namespace) -> int:
    result = retrieve_notes(
        _config(arguments.vault), tuple(arguments.note_id), arguments.query, arguments.used_chars
    )
    print(
        json.dumps(
            {
                "excerpt_chars": result.excerpt_chars,
                "total_chars": result.total_chars,
                "max_chars": result.max_chars,
                "insufficient_context": result.insufficient_context,
                "excerpts": [
                    {
                        "note_id": item.note_id,
                        "title": item.title,
                        "note_path": item.note_path,
                        "heading": item.heading,
                        "text": item.text,
                        "chars_used": item.chars_used,
                    }
                    for item in result.excerpts
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0


def _check_payload(result: IndexCheckResult) -> dict[str, int | str]:
    return {
        "note_count": result.note_count,
        "fts_count": result.fts_count,
        "url_count": result.url_count,
        "missing_path_count": result.missing_path_count,
        "quick_check": result.quick_check,
    }


def _render_plist(arguments: argparse.Namespace) -> int:
    script = Path(__file__).resolve()
    uv = arguments.uv
    if not uv.is_absolute():
        resolved = shutil.which(str(uv))
        if resolved is None:
            raise SystemExit("uv 실행 파일을 찾을 수 없습니다. --uv에 절대 경로를 지정하세요.")
        uv = Path(resolved)
    vault = arguments.vault.resolve()
    if arguments.command == "render-health-plist":
        try:
            launch_agent.prepare_health_log_directory(vault)
        except launch_agent.HealthLogPathError:
            raise SystemExit("health log directory is unsafe") from None
    renderer = launch_agent.render_health_launch_agent if arguments.command == "render-health-plist" else launch_agent.render_launch_agent
    print(renderer(script, vault, script.parent, uv, arguments.home))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    if arguments.command == "scan":
        return _process(arguments, False)
    if arguments.command == "daily":
        return _process(arguments, True)
    if arguments.command == "sync-index":
        return _sync(arguments)
    if arguments.command == "search":
        return _search(arguments)
    if arguments.command == "retrieve":
        return _retrieve(arguments)
    if arguments.command == "index-check":
        print(json.dumps(_check_payload(check_index(_config(arguments.vault), arguments.full)), ensure_ascii=False))
        return 0
    if arguments.command == "knowledge-check":
        result = check_knowledge_health(arguments.vault.resolve(), datetime.now(UTC))
        print(json.dumps(knowledge_health_payload(result), ensure_ascii=False))
        return 0
    if arguments.command == "index-rebuild":
        config = _config(arguments.vault)
        with _write_lock(config) as acquired:
            if not acquired:
                print(json.dumps({"status": "already_running"}, ensure_ascii=False))
                return 0
            result = rebuild_index(config, datetime.now(UTC))
        print(json.dumps({"status": "ok", "index": _sync_payload(result)}, ensure_ascii=False))
        return 0
    if arguments.command == "cleanup":
        moved = cleanup_expired(_config(arguments.vault), datetime.now(UTC), arguments.trash)
        print(json.dumps({"trashed": [str(item) for item in moved]}, ensure_ascii=False))
        return 0
    return _render_plist(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
