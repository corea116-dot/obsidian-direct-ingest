from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from .errors import IndexUnavailableError
from .index_db import read_index_state
from .index_models import (
    KnowledgeCandidatePayload,
    KnowledgeHealthPayload,
    KnowledgeHealthResult,
    KnowledgeHealthStatus,
)
from .knowledge_candidates import (
    DETAIL_CHAR_LIMIT,
    PATH_CHAR_LIMIT,
    RELATED_PATH_CHAR_LIMIT,
    RELATED_PATH_LIMIT,
    scan_candidates,
)
from .readonly_index import UnsafeIndexError, open_readonly_index

STALE_AFTER: Final = timedelta(hours=26)


def check_knowledge_health(vault: Path, now: datetime) -> KnowledgeHealthResult:
    """Inspect only the existing SQLite snapshot and return bounded candidates."""
    try:
        with open_readonly_index(vault) as connection:
            status = _index_status(connection, now)
            if status != "ok":
                return _empty_result(status)
            candidate_count, candidates = scan_candidates(connection, now.date())
    except (IndexUnavailableError, UnsafeIndexError, sqlite3.DatabaseError):
        return _empty_result("index-unavailable")
    return KnowledgeHealthResult(
        "ok",
        0,
        0,
        candidate_count,
        len(candidates),
        candidate_count > len(candidates),
        candidates,
    )


def knowledge_health_payload(result: KnowledgeHealthResult) -> KnowledgeHealthPayload:
    """Convert the typed result to the stable CLI JSON shape."""
    candidates: list[KnowledgeCandidatePayload] = [
        {
            "severity": item.severity,
            "kind": item.kind,
            "path": item.path[:PATH_CHAR_LIMIT],
            "related_paths": [
                value[:RELATED_PATH_CHAR_LIMIT]
                for value in item.related_paths[:RELATED_PATH_LIMIT]
            ],
            "detail": item.detail[:DETAIL_CHAR_LIMIT],
        }
        for item in result.candidates
    ]
    return {
        "status": result.status,
        "model_calls": result.model_calls,
        "filesystem_reads": result.filesystem_reads,
        "candidate_count": result.candidate_count,
        "returned_count": result.returned_count,
        "truncated": result.truncated,
        "candidates": candidates,
    }


def _empty_result(status: KnowledgeHealthStatus) -> KnowledgeHealthResult:
    return KnowledgeHealthResult(status, 0, 0, 0, 0, False, ())


def _index_status(connection: sqlite3.Connection, now: datetime) -> KnowledgeHealthStatus:
    state = read_index_state(connection)
    if state.last_error or state.last_successful_sync_at is None:
        return "index-stale"
    try:
        synced_at = datetime.fromisoformat(state.last_successful_sync_at)
    except ValueError:
        return "index-stale"
    if synced_at.utcoffset() is None or now.utcoffset() is None:
        return "index-stale"
    return "index-stale" if now - synced_at > STALE_AFTER else "ok"
