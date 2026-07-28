from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .capture_path import scoped_capture_note
from .errors import IndexUnavailableError
from .index_models import IndexSyncResult, SearchResult
from .indexing import sync_index
from .models import (
    CaptureOrigin,
    CapturePostflightResult,
    CapturePostflightState,
    IngestConfig,
)
from .note_validation import ValidationReport, validate_text
from .search import capture_query, routing_search
from .storage import (
    persist_capture_postflight_pending,
    remove_capture_postflight_pending,
)


class CapturePostflightAdapters(Protocol):
    def validate(self, path: Path, text: str) -> ValidationReport: ...

    def sync(self, config: IngestConfig, now: datetime, path: Path) -> IndexSyncResult: ...

    def search(self, config: IngestConfig, query: str, now: datetime) -> SearchResult: ...


@dataclass(frozen=True, slots=True)
class _DefaultAdapters:
    include_system: bool

    def validate(self, path: Path, text: str) -> ValidationReport:
        return validate_text(path, text)

    def sync(self, config: IngestConfig, now: datetime, path: Path) -> IndexSyncResult:
        return sync_index(config, now, path=path)

    def search(self, config: IngestConfig, query: str, now: datetime) -> SearchResult:
        return routing_search(config, query, now, include_system=self.include_system)


def run_capture_postflight(
    config: IngestConfig,
    path: Path,
    capture_origin: CaptureOrigin,
    now: datetime,
    *,
    adapters: CapturePostflightAdapters | None = None,
) -> CapturePostflightResult:
    active_adapters = (
        adapters
        if adapters is not None
        else _DefaultAdapters(include_system=capture_origin is CaptureOrigin.TRUSTED_CONVERSATION)
    )
    scoped_path, boundary_issue = scoped_capture_note(config, path)
    if boundary_issue is not None:
        return _result(path, capture_origin, CapturePostflightState.HELD, (boundary_issue,))
    try:
        text = scoped_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return _result(
            scoped_path,
            capture_origin,
            CapturePostflightState.HELD,
            ("postflight.note-unreadable",),
        )
    validation = active_adapters.validate(scoped_path, text)
    if not validation.is_valid:
        _remove_pending(config, scoped_path)
        return _result(
            scoped_path,
            capture_origin,
            CapturePostflightState.HELD,
            tuple(issue.code for issue in validation.issues),
        )
    future_query = capture_query(text)
    try:
        sync_result = active_adapters.sync(config, now, scoped_path)
    except (IndexUnavailableError, OSError, sqlite3.DatabaseError, UnicodeError):
        return _pending(
            config,
            scoped_path,
            capture_origin,
            future_query,
            ("index.path-upsert-failed",),
            1,
            now,
        )
    if sync_result.error_count:
        return _pending(
            config,
            scoped_path,
            capture_origin,
            future_query,
            ("index.path-upsert-failed",),
            sync_result.error_count,
            now,
        )
    try:
        search_result = active_adapters.search(config, future_query, now)
    except (IndexUnavailableError, OSError, sqlite3.DatabaseError, UnicodeError):
        return _pending(
            config,
            scoped_path,
            capture_origin,
            future_query,
            ("search.index-unavailable",),
            sync_result.error_count,
            now,
        )
    top_paths = tuple(card.note_path for card in search_result.cards[:3])
    relative = scoped_path.relative_to(config.vault.resolve()).as_posix()
    rank = next(
        (index for index, note_path in enumerate(top_paths, 1) if note_path == relative),
        None,
    )
    if search_result.fallback_reason is not None:
        return _pending(
            config,
            scoped_path,
            capture_origin,
            future_query,
            ("search.index-unavailable",),
            sync_result.error_count,
            now,
            top_paths,
        )
    if rank is None:
        return _pending(
            config,
            scoped_path,
            capture_origin,
            future_query,
            ("search.rediscovery-miss",),
            sync_result.error_count,
            now,
            top_paths,
        )
    if not _remove_pending(config, scoped_path):
        return _result(
            scoped_path,
            capture_origin,
            CapturePostflightState.SAVED_INDEX_PENDING,
            ("storage.pending-clear-failed",),
            future_query,
            rank=rank,
            top_paths=top_paths,
            index_error_count=sync_result.error_count,
        )
    return _result(
        scoped_path,
        capture_origin,
        CapturePostflightState.SEARCHABLE,
        future_query=future_query,
        rank=rank,
        top_paths=top_paths,
        index_error_count=sync_result.error_count,
    )


def _result(
    path: Path,
    capture_origin: CaptureOrigin,
    state: CapturePostflightState,
    issue_codes: tuple[str, ...] = (),
    future_query: str = "",
    rank: int | None = None,
    top_paths: tuple[str, ...] = (),
    index_error_count: int = 0,
    pending_recorded: bool = False,
) -> CapturePostflightResult:
    return CapturePostflightResult(
        path,
        capture_origin,
        state,
        issue_codes,
        future_query,
        rank,
        top_paths,
        index_error_count,
        pending_recorded,
    )


def _pending(
    config: IngestConfig,
    path: Path,
    capture_origin: CaptureOrigin,
    query: str,
    issue_codes: tuple[str, ...],
    index_error_count: int,
    now: datetime,
    top_paths: tuple[str, ...] = (),
) -> CapturePostflightResult:
    try:
        persist_capture_postflight_pending(
            config.database,
            path,
            capture_origin,
            issue_codes[0],
            now.isoformat(),
        )
    except (OSError, sqlite3.DatabaseError):
        recorded = False
    else:
        recorded = True
    codes = issue_codes if recorded else (*issue_codes, "storage.pending-write-failed")
    return _result(
        path,
        capture_origin,
        CapturePostflightState.SAVED_INDEX_PENDING,
        codes,
        query,
        top_paths=top_paths,
        index_error_count=index_error_count,
        pending_recorded=recorded,
    )


def _remove_pending(config: IngestConfig, path: Path) -> bool:
    try:
        remove_capture_postflight_pending(config.database, path)
    except (OSError, sqlite3.DatabaseError):
        return False
    return True
