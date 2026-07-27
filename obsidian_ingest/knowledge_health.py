from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Final

from .index_db import read_index_state
from .index_models import (
    KnowledgeCandidate,
    KnowledgeCandidatePayload,
    KnowledgeHealthPayload,
    KnowledgeHealthResult,
    KnowledgeHealthStatus,
)
from .models import IngestConfig

MAX_CANDIDATES: Final = 10
STALE_AFTER: Final = timedelta(hours=26)
REVIEW_AFTER_DAYS: Final = 120
EXCLUDED_REVIEW_STATUSES: Final = frozenset({"archived", "rejected", "discarded"})
LINK_PATTERN: Final = re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
FRONTMATTER_FIELD_PATTERN: Final = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", re.MULTILINE
)


@dataclass(frozen=True, slots=True)
class _HealthNote:
    note_path: str
    title: str
    aliases: str
    domain: str
    resource_type: str
    projects: str
    keywords: str
    status: str
    source_verification: str
    body: str


def check_knowledge_health(vault: Path, now: datetime) -> KnowledgeHealthResult:
    """Inspect only the existing SQLite snapshot and return bounded candidates."""
    database = IngestConfig(vault, Path(), 0, 0).database
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    except sqlite3.Error:
        return _empty_result("index-unavailable")
    try:
        connection.execute("PRAGMA query_only = ON")
        status = _index_status(connection, now)
        if status != "ok":
            return _empty_result(status)
        notes = _notes(connection)
        candidates = _candidates(connection, notes, now.date())
    except sqlite3.DatabaseError:
        return _empty_result("index-unavailable")
    finally:
        connection.close()
    ordered = tuple(sorted(candidates, key=lambda item: (item.severity, item.path, item.kind)))
    returned = ordered[:MAX_CANDIDATES]
    return KnowledgeHealthResult(
        "ok", 0, 0, len(ordered), len(returned), len(ordered) > len(returned), returned
    )


def knowledge_health_payload(result: KnowledgeHealthResult) -> KnowledgeHealthPayload:
    """Convert the typed result to the stable CLI JSON shape."""
    candidates: list[KnowledgeCandidatePayload] = [
        {
            "severity": item.severity,
            "kind": item.kind,
            "path": item.path,
            "related_paths": list(item.related_paths),
            "detail": item.detail,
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
    return "index-stale" if now - synced_at > STALE_AFTER else "ok"


def _notes(connection: sqlite3.Connection) -> tuple[_HealthNote, ...]:
    rows = connection.execute(
        "SELECT note_path, title, aliases, domain, resource_type, projects, keywords, "
        "status, source_verification, body FROM notes_metadata ORDER BY note_path"
    ).fetchall()
    return tuple(_HealthNote(*(str(value) for value in row)) for row in rows)


def _candidates(
    connection: sqlite3.Connection, notes: tuple[_HealthNote, ...], today: date
) -> list[KnowledgeCandidate]:
    candidates: list[KnowledgeCandidate] = []
    targets = _link_targets(notes)
    incoming: set[str] = set()
    for note in notes:
        for raw_target in LINK_PATTERN.findall(note.body):
            target = targets.get(_normalize(raw_target))
            if target is None:
                candidates.append(
                    KnowledgeCandidate(1, "broken-link", note.note_path, (), raw_target.strip())
                )
            else:
                incoming.add(target)
        missing = _missing_fields(note)
        if missing:
            candidates.append(
                KnowledgeCandidate(3, "missing-metadata", note.note_path, (), ",".join(missing))
            )
        reviewed = _frontmatter_value(note.body, "last_reviewed")
        if _review_is_stale(reviewed, note.status, today):
            candidates.append(
                KnowledgeCandidate(4, "stale-review", note.note_path, (), reviewed)
            )
    candidates.extend(_duplicate_candidates(connection, notes))
    candidates.extend(
        KnowledgeCandidate(5, "orphan", note.note_path, (), "no-incoming-links")
        for note in notes
        if _is_general(note) and note.note_path not in incoming
    )
    candidates.extend(_overlap_candidates(notes))
    return candidates


def _link_targets(notes: tuple[_HealthNote, ...]) -> dict[str, str]:
    targets: dict[str, str] = {}
    for note in notes:
        path = Path(note.note_path)
        keys = {note.title, path.stem, path.with_suffix("").as_posix()}
        keys.update(_list_values(note.aliases))
        for key in keys:
            targets.setdefault(_normalize(key), note.note_path)
    return targets


def _missing_fields(note: _HealthNote) -> tuple[str, ...]:
    values = {
        "source_verification": note.source_verification,
        "status": note.status,
        "last_reviewed": _frontmatter_value(note.body, "last_reviewed"),
    }
    return tuple(key for key, value in values.items() if not value)


def _frontmatter_value(body: str, key: str) -> str:
    if not body.startswith("---\n"):
        return ""
    closing = body.find("\n---", 4)
    if closing < 0:
        return ""
    return next(
        (
            match.group(2).strip().strip("\"'")
            for match in FRONTMATTER_FIELD_PATTERN.finditer(body[4:closing])
            if match.group(1) == key
        ),
        "",
    )


def _review_is_stale(reviewed: str, status: str, today: date) -> bool:
    if not reviewed or status.casefold() in EXCLUDED_REVIEW_STATUSES:
        return False
    try:
        reviewed_date = date.fromisoformat(reviewed)
    except ValueError:
        return False
    return (today - reviewed_date).days >= REVIEW_AFTER_DAYS


def _duplicate_candidates(
    connection: sqlite3.Connection, notes: tuple[_HealthNote, ...]
) -> list[KnowledgeCandidate]:
    candidates: list[KnowledgeCandidate] = []
    titles: dict[str, list[str]] = {}
    for note in notes:
        titles.setdefault(_normalize(note.title), []).append(note.note_path)
    for title, paths in titles.items():
        if title and len(paths) > 1:
            candidates.append(KnowledgeCandidate(2, "duplicate-title", paths[0], tuple(paths[1:]), title))
    rows = connection.execute(
        "SELECT normalized_url, GROUP_CONCAT(note_path, char(10)) "
        "FROM note_urls JOIN notes_metadata USING(note_id) GROUP BY normalized_url HAVING COUNT(*) > 1"
    ).fetchall()
    for url, joined_paths in rows:
        paths = sorted(str(joined_paths).splitlines())
        candidates.append(KnowledgeCandidate(2, "duplicate-url", paths[0], tuple(paths[1:]), str(url)))
    return candidates


def _overlap_candidates(notes: tuple[_HealthNote, ...]) -> list[KnowledgeCandidate]:
    candidates: list[KnowledgeCandidate] = []
    for index, left in enumerate(notes):
        left_terms = set(_list_values(left.projects)) | set(_list_values(left.keywords))
        for right in notes[index + 1 :]:
            shared = sorted(left_terms & (set(_list_values(right.projects)) | set(_list_values(right.keywords))))
            if left.domain and left.domain == right.domain and len(shared) >= 2:
                candidates.append(
                    KnowledgeCandidate(
                        6, "synthesis-overlap", left.note_path, (right.note_path,), ",".join(shared)
                    )
                )
    return candidates


def _is_general(note: _HealthNote) -> bool:
    return (
        note.resource_type not in {"system-decision", "knowledge-hub"}
        and not note.note_path.startswith(("지식 시스템/", "템플릿/"))
    )


def _list_values(raw: str) -> tuple[str, ...]:
    return tuple(
        value.strip().strip("\"'").casefold()
        for value in raw.strip("[]").split(",")
        if value.strip()
    )


def _normalize(value: str) -> str:
    return " ".join(value.strip().removesuffix(".md").casefold().split())
