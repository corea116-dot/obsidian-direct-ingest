from __future__ import annotations

import re
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from .index_db import index_available, read_index_state
from .index_models import RetrievalResult, SearchExcerpt, SearchResult
from .models import IngestConfig
from .search_ranking import (
    CARD_CHAR_LIMIT,
    MAX_CANDIDATES,
    RankedNote,
    candidate_rows,
    cards,
    clip,
    matches,
)

MAX_NOTES: Final = 3
EXCERPT_CHAR_LIMIT: Final = 11_000
NOTE_EXCERPT_LIMIT: Final = 6_000
VAULT_CHAR_LIMIT: Final = 15_000
STALE_AFTER: Final = timedelta(hours=26)
HEADING_PATTERN: Final = re.compile(r"^#{1,6} (.+)$")
ROUTING_MAX_CANDIDATES: Final = 10
ROUTING_MAX_CARDS: Final = 3
ROUTING_CARD_CHAR_LIMIT: Final = 2_000


@dataclass(frozen=True, slots=True)
class _SearchRequest:
    """One FTS-only or normal search operation with an explicit resource budget."""

    query: str
    now: datetime
    include_system: bool
    max_candidates: int
    max_cards: int
    max_chars: int
    allow_fallback: bool


def search_notes(
    config: IngestConfig, query: str, now: datetime, include_system: bool = False
) -> SearchResult:
    return _search(
        config,
        _SearchRequest(
            query,
            now,
            include_system,
            MAX_CANDIDATES,
            8,
            CARD_CHAR_LIMIT,
            True,
        ),
    )


def routing_search(
    config: IngestConfig, query: str, now: datetime, include_system: bool = False
) -> SearchResult:
    """Search only the current FTS index with the low-cost routing budget."""
    return _search(
        config,
        _SearchRequest(
            query,
            now,
            include_system,
            ROUTING_MAX_CANDIDATES,
            ROUTING_MAX_CARDS,
            ROUTING_CARD_CHAR_LIMIT,
            False,
        ),
    )


def _search(config: IngestConfig, request: _SearchRequest) -> SearchResult:
    try:
        connection = sqlite3.connect(f"file:{config.database}?mode=ro", uri=True)
    except sqlite3.Error as error:
        return _unavailable_search(config, request, f"index-unavailable:{error.__class__.__name__}")
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        if not index_available(connection):
            return _unavailable_search(config, request, "index-unavailable:fts-missing")
        state = read_index_state(connection)
        rows = candidate_rows(
            connection,
            request.query,
            include_system=request.include_system,
            max_candidates=request.max_candidates,
        )
        result_cards = cards(
            rows,
            request.query,
            max_cards=request.max_cards,
            char_limit=request.max_chars,
        )
        return SearchResult(
            cards=result_cards,
            candidate_count=len(rows),
            chars_used=sum(card.chars_used for card in result_cards),
            max_chars=request.max_chars,
            index_last_synced_at=state.last_successful_sync_at,
            index_stale=_is_stale(state.last_successful_sync_at, state.last_error, request.now),
            fallback_used=False,
            fallback_reason=None,
        )
    except sqlite3.DatabaseError as error:
        return _unavailable_search(config, request, f"index-unavailable:{error.__class__.__name__}")
    finally:
        connection.close()


def _unavailable_search(config: IngestConfig, request: _SearchRequest, reason: str) -> SearchResult:
    if request.allow_fallback:
        return _fallback_search(config, request.query, reason)
    return SearchResult((), 0, 0, request.max_chars, None, True, False, reason)


def retrieve_notes(
    config: IngestConfig, note_ids: tuple[int, ...], query: str, used_chars: int
) -> RetrievalResult:
    selected = tuple(dict.fromkeys(note_ids))[:MAX_NOTES]
    remaining = max(0, min(EXCERPT_CHAR_LIMIT, VAULT_CHAR_LIMIT - max(0, used_chars)))
    if not selected or remaining == 0:
        return RetrievalResult((), 0, max(0, used_chars), VAULT_CHAR_LIMIT, bool(selected))
    try:
        connection = sqlite3.connect(f"file:{config.database}?mode=ro", uri=True)
    except sqlite3.Error:
        return RetrievalResult((), 0, max(0, used_chars), VAULT_CHAR_LIMIT, True)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        if not index_available(connection):
            return RetrievalResult((), 0, max(0, used_chars), VAULT_CHAR_LIMIT, True)
        rows = _selected_rows(connection, selected)
    except sqlite3.DatabaseError:
        return RetrievalResult((), 0, max(0, used_chars), VAULT_CHAR_LIMIT, True)
    finally:
        connection.close()
    excerpts: list[SearchExcerpt] = []
    for note_id in selected:
        row = rows.get(note_id)
        if row is None or remaining == 0:
            continue
        title, note_path, body = row
        excerpt = _excerpt(note_id, title, note_path, body, query, min(remaining, NOTE_EXCERPT_LIMIT))
        if excerpt is None:
            continue
        excerpts.append(excerpt)
        remaining -= excerpt.chars_used
    excerpt_chars = sum(item.chars_used for item in excerpts)
    return RetrievalResult(
        tuple(excerpts),
        excerpt_chars,
        max(0, used_chars) + excerpt_chars,
        VAULT_CHAR_LIMIT,
        len(excerpts) < len(selected),
    )


def _selected_rows(
    connection: sqlite3.Connection, note_ids: tuple[int, ...]
) -> dict[int, tuple[str, str, str]]:
    placeholders = ",".join("?" for _ in note_ids)
    rows = connection.execute(
        f"SELECT note_id, title, note_path, body FROM notes_metadata WHERE note_id IN ({placeholders})",
        note_ids,
    ).fetchall()
    return {
        int(row["note_id"]): (str(row["title"]), str(row["note_path"]), str(row["body"]))
        for row in rows
    }


def _excerpt(
    note_id: int, title: str, note_path: str, body: str, query: str, limit: int
) -> SearchExcerpt | None:
    overhead = len(title) + len(note_path) + 2
    if overhead >= limit:
        return None
    heading, text = _best_section(body, query)
    available = limit - overhead - len(heading)
    if available <= 0:
        return None
    fitted = clip(text, available)
    chars = overhead + len(heading) + len(fitted)
    return SearchExcerpt(note_id, title, note_path, heading, fitted, chars)


def _best_section(body: str, query: str) -> tuple[str, str]:
    sections: list[tuple[str, str]] = []
    heading = "본문"
    lines: list[str] = []
    for line in body.splitlines():
        match = HEADING_PATTERN.fullmatch(line)
        if match is not None:
            sections.append((heading, "\n".join(lines).strip()))
            heading = match.group(1).strip()
            lines = []
        else:
            lines.append(line)
    sections.append((heading, "\n".join(lines).strip()))
    return max(sections, key=lambda item: (matches(item[0] + "\n" + item[1], query), -len(item[1])))


def _is_stale(last_sync: str | None, last_error: str | None, now: datetime) -> bool:
    if last_error or last_sync is None:
        return True
    try:
        return now - datetime.fromisoformat(last_sync) > STALE_AFTER
    except ValueError:
        return True


def _fallback_search(config: IngestConfig, query: str, reason: str) -> SearchResult:
    command = (
        "rg", "--files-with-matches", "--max-count", "1", "--glob", "*.md", "--",
        query, str(config.vault),
    )
    try:
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError:
        return SearchResult((), 0, 0, CARD_CHAR_LIMIT, None, True, True, reason)
    rows: list[RankedNote] = []
    for position, path_text in enumerate(completed.stdout.splitlines()[:MAX_CANDIDATES], start=1):
        path = Path(path_text)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        title_match = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
        title = title_match.group(1).strip() if title_match else path.stem
        rows.append(RankedNote(position, title, str(path), "", "", "", "", "", "", "", "", "", ""))
    result_cards = cards(tuple(rows), query)
    return SearchResult(
        result_cards, len(rows), sum(card.chars_used for card in result_cards), CARD_CHAR_LIMIT,
        None, True, True, reason,
    )
