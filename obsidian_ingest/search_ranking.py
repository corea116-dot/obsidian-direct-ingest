from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Final

from .index_models import SearchCard

MAX_CANDIDATES: Final = 20
MAX_CARDS: Final = 8
CARD_CHAR_LIMIT: Final = 4_000
TOKEN_PATTERN: Final = re.compile(r"[0-9A-Za-z가-힣_-]{2,}")


@dataclass(frozen=True, slots=True)
class RankedNote:
    note_id: int
    title: str
    note_path: str
    domain: str
    status: str
    source_verification: str
    summary: str
    search_card: str
    aliases: str
    keywords: str
    use_when: str
    headings: str
    body: str


def candidate_rows(
    connection: sqlite3.Connection,
    query: str,
    *,
    include_system: bool = False,
    max_candidates: int = MAX_CANDIDATES,
) -> tuple[RankedNote, ...]:
    ids = _fts_ids(connection, "notes_fts", _unicode_query(query), max_candidates)
    trigram_query = _trigram_query(query)
    if trigram_query is not None:
        ids += _fts_ids(connection, "notes_fts_trigram", trigram_query, max_candidates)
    unique_ids = tuple(dict.fromkeys(ids))
    if not unique_ids:
        return ()
    placeholders = ",".join("?" for _ in unique_ids)
    system_filter = "" if include_system else " AND note_path NOT LIKE '지식 시스템/%'"
    rows = connection.execute(
        "SELECT note_id, title, note_path, domain, status, source_verification, summary, search_card, "
        "aliases, keywords, use_when, headings, body FROM notes_metadata "
        f"WHERE note_id IN ({placeholders}) AND status != 'archived'{system_filter}",
        unique_ids,
    ).fetchall()
    notes = tuple(_ranked_note(row) for row in rows)
    return tuple(sorted(notes, key=lambda note: (-score_row(note, query), note.note_id))[:max_candidates])


def cards(
    rows: tuple[RankedNote, ...],
    query: str,
    *,
    max_cards: int = MAX_CARDS,
    char_limit: int = CARD_CHAR_LIMIT,
) -> tuple[SearchCard, ...]:
    result: list[SearchCard] = []
    remaining = char_limit
    for row in rows:
        if len(result) == max_cards or remaining == 0:
            break
        card = _card(row, query, remaining)
        if card is None:
            continue
        result.append(card)
        remaining -= card.chars_used
    return tuple(result)


def matches(value: str, query: str) -> int:
    normalized = value.casefold()
    terms = TOKEN_PATTERN.findall(query.casefold())
    count = sum(normalized.count(term) for term in terms)
    compact_query = "".join(query.casefold().split())
    if len(compact_query) >= 3 and compact_query in "".join(normalized.split()):
        count += 1
    return count


def clip(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return "…"
    return text[: limit - 1] + "…"


def _ranked_note(row: sqlite3.Row) -> RankedNote:
    return RankedNote(
        int(row["note_id"]), str(row["title"]), str(row["note_path"]), str(row["domain"]),
        str(row["status"]), str(row["source_verification"]), str(row["summary"]),
        str(row["search_card"]), str(row["aliases"]), str(row["keywords"]),
        str(row["use_when"]), str(row["headings"]), str(row["body"]),
    )


def _fts_ids(
    connection: sqlite3.Connection, table: str, query: str | None, limit: int
) -> tuple[int, ...]:
    if query is None:
        return ()
    weights = "8.0, 6.0, 6.0, 6.0, 4.0, 4.0, 2.0, 1.0" if table == "notes_fts" else "8.0, 6.0, 6.0, 4.0"
    rows = connection.execute(
        f"SELECT note_id FROM {table} WHERE {table} MATCH ? "
        f"ORDER BY bm25({table}, {weights}) LIMIT ?",
        (query, limit),
    ).fetchall()
    return tuple(int(row["note_id"]) for row in rows)


def _unicode_query(query: str) -> str | None:
    terms = TOKEN_PATTERN.findall(query)
    if not terms:
        return None
    return " OR ".join(_quoted(term) for term in terms)


def _trigram_query(query: str) -> str | None:
    compact = "".join(query.split())
    if len(compact) < 3:
        return None
    return _quoted(compact)


def _quoted(value: str) -> str:
    return f'"{value.replace("\"", "\"\"")}"'


def score_row(note: RankedNote, query: str) -> float:
    fields = (
        note.title, note.summary, note.search_card, note.aliases, note.keywords,
        note.use_when, note.headings, note.body,
    )
    weights = (8.0, 4.0, 4.0, 6.0, 6.0, 6.0, 2.0, 1.0)
    score = sum(weight * matches(value, query) for value, weight in zip(fields, weights, strict=True))
    return score + _status_bonus(note.status) + _verification_bonus(note.source_verification)


def _status_bonus(status: str) -> float:
    return {"adopted": 5.0, "tested": 4.0, "verified": 3.0, "partial": 2.0}.get(status, 0.0)


def _verification_bonus(verification: str) -> float:
    return {"verified": 2.0, "partial": 1.0}.get(verification, 0.0)


def _card(note: RankedNote, query: str, limit: int) -> SearchCard | None:
    fixed = "\n".join(
        (note.title, note.note_path, note.domain, note.status, note.source_verification)
    )
    if not fixed:
        return None
    if len(fixed) > limit:
        title = clip(note.title, limit)
        return SearchCard(note.note_id, title, "", "", "", "", "", "", 0.0, len(title))
    remaining = limit - len(fixed)
    summary = clip(note.summary, remaining // 2)
    search_card = clip(note.search_card, remaining - len(summary))
    chars = len(fixed) + len(summary) + len(search_card)
    return SearchCard(
        note.note_id, note.title, note.note_path, note.domain, note.status,
        note.source_verification, summary, search_card, score_row(note, query), chars,
    )
