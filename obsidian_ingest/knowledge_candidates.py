from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

from .index_models import KnowledgeCandidate

MAX_CANDIDATES: Final = 10
PATH_CHAR_LIMIT: Final = 240
DETAIL_CHAR_LIMIT: Final = 160
RELATED_PATH_LIMIT: Final = 3
RELATED_PATH_CHAR_LIMIT: Final = 240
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
    status: str
    source_verification: str
    terms: tuple[str, ...]


class _CandidateBuffer:
    __slots__ = ("count", "items")

    count: int
    items: list[KnowledgeCandidate]

    def __init__(self) -> None:
        self.count = 0
        self.items = []

    def accepts(self, severity: int, path: str, kind: str) -> bool:
        key = (severity, path, kind)
        return len(self.items) < MAX_CANDIDATES or key < _candidate_key(self.items[-1])

    def add(
        self, severity: int, kind: str, path: str, related_paths: tuple[str, ...], detail: str
    ) -> None:
        self.count += 1
        if not self.accepts(severity, path, kind):
            return
        self.items.append(
            KnowledgeCandidate(
                severity,
                kind,
                path,
                tuple(value[:RELATED_PATH_CHAR_LIMIT] for value in related_paths[:RELATED_PATH_LIMIT]),
                detail[:DETAIL_CHAR_LIMIT],
            )
        )
        self.items.sort(key=_candidate_key)
        del self.items[MAX_CANDIDATES:]

    def add_count(self, count: int) -> None:
        self.count += count


def scan_candidates(
    connection: sqlite3.Connection, today: date
) -> tuple[int, tuple[KnowledgeCandidate, ...]]:
    notes = _notes(connection)
    candidates = _CandidateBuffer()
    targets = _link_targets(notes)
    incoming: set[str] = set()
    by_path = {note.note_path: note for note in notes}
    bodies = connection.execute("SELECT note_path, body FROM notes_metadata ORDER BY note_path")
    for note_path, body_value in bodies:
        note = by_path[str(note_path)]
        body = str(body_value)
        for raw_target in LINK_PATTERN.findall(body):
            target = targets.get(_normalize(raw_target))
            if target is None:
                candidates.add(1, "broken-link", note.note_path, (), raw_target.strip())
            else:
                incoming.add(target)
        missing = _missing_fields(note, body)
        if missing:
            candidates.add(3, "missing-metadata", note.note_path, (), ",".join(missing))
        reviewed = _frontmatter_value(body, "last_reviewed")
        if _review_is_stale(reviewed, note.status, today):
            candidates.add(4, "stale-review", note.note_path, (), reviewed)
    _duplicate_candidates(connection, notes, candidates)
    for note in notes:
        if _is_general(note) and note.note_path not in incoming:
            candidates.add(5, "orphan", note.note_path, (), "no-incoming-links")
    _overlap_candidates(notes, candidates)
    return candidates.count, tuple(candidates.items)


def _notes(connection: sqlite3.Connection) -> tuple[_HealthNote, ...]:
    rows = connection.execute(
        "SELECT note_path, title, aliases, domain, resource_type, status, source_verification, "
        "related_projects, keywords FROM notes_metadata ORDER BY note_path"
    ).fetchall()
    return tuple(
        _HealthNote(
            str(row[0]),
            str(row[1]),
            str(row[2]),
            str(row[3]),
            str(row[4]),
            str(row[5]),
            str(row[6]),
            tuple(sorted(set(_list_values(str(row[7]))) | set(_list_values(str(row[8]))))),
        )
        for row in rows
    )


def _link_targets(notes: tuple[_HealthNote, ...]) -> dict[str, str]:
    targets: dict[str, str] = {}
    for note in notes:
        path = Path(note.note_path)
        keys = {note.title, path.stem, path.with_suffix("").as_posix()}
        keys.update(_list_values(note.aliases))
        for key in keys:
            targets.setdefault(_normalize(key), note.note_path)
    return targets


def _missing_fields(note: _HealthNote, body: str) -> tuple[str, ...]:
    values = {
        "source_verification": note.source_verification,
        "status": note.status,
        "last_reviewed": _frontmatter_value(body, "last_reviewed"),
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
    connection: sqlite3.Connection,
    notes: tuple[_HealthNote, ...],
    candidates: _CandidateBuffer,
) -> None:
    titles: dict[str, list[str]] = {}
    for note in notes:
        titles.setdefault(_normalize(note.title), []).append(note.note_path)
    for title, paths in titles.items():
        if title and len(paths) > 1:
            candidates.add(2, "duplicate-title", paths[0], tuple(paths[1:]), title)
    rows = connection.execute(
        "SELECT normalized_url, note_path FROM note_urls JOIN notes_metadata USING(note_id) "
        "ORDER BY normalized_url, note_path"
    )
    current = ""
    paths: list[str] = []
    for url_value, path_value in rows:
        url = str(url_value)
        if current and url != current and len(paths) > 1:
            candidates.add(2, "duplicate-url", paths[0], tuple(paths[1:]), current)
        if url != current:
            current, paths = url, []
        if len(paths) <= RELATED_PATH_LIMIT:
            paths.append(str(path_value))
    if current and len(paths) > 1:
        candidates.add(2, "duplicate-url", paths[0], tuple(paths[1:]), current)


def _overlap_candidates(notes: tuple[_HealthNote, ...], candidates: _CandidateBuffer) -> None:
    inverted: dict[tuple[str, str], int] = {}
    for index, note in enumerate(notes):
        if not note.domain:
            continue
        for term in note.terms:
            key = (note.domain, term)
            inverted[key] = inverted.get(key, 0) | (1 << index)
    for index, left in enumerate(notes):
        if not left.domain:
            continue
        once = twice = 0
        future = ~((1 << (index + 1)) - 1)
        for term in left.terms:
            matches = inverted.get((left.domain, term), 0) & future
            twice |= once & matches
            once |= matches
        overlap_count = twice.bit_count()
        offered = 0
        while twice and candidates.accepts(6, left.note_path, "synthesis-overlap"):
            bit = twice & -twice
            right = notes[bit.bit_length() - 1]
            shared = sorted(set(left.terms) & set(right.terms))
            candidates.add(6, "synthesis-overlap", left.note_path, (right.note_path,), ",".join(shared))
            offered += 1
            twice ^= bit
        candidates.add_count(overlap_count - offered)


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
    normalized = value.strip()
    if normalized.casefold().endswith(".md"):
        normalized = normalized[:-3]
    return " ".join(normalized.casefold().split())


def _candidate_key(candidate: KnowledgeCandidate) -> tuple[int, str, str]:
    return candidate.severity, candidate.path, candidate.kind
