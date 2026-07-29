from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Final

from .errors import IndexUnavailableError
from .index_db import ensure_index_schema, index_available, set_index_state
from .index_models import IndexCheckResult, IndexedNote, IndexSyncResult
from .markdown_index import read_indexed_note
from .models import IngestConfig
from .storage import open_database

EXCLUDED_FOLDERS: Final = frozenset({".obsidian", ".obsidian-ingest", "수신함", "템플릿"})


def sync_index(config: IngestConfig, now: datetime, path: Path | None = None) -> IndexSyncResult:
    timestamp = now.isoformat()
    with open_database(config.database) as connection:
        ensure_index_schema(connection)
        paths, full_sync, initial_errors, deleted_relative = _index_paths(config, path)
        existing = _existing_records(connection)
        scanned_count = len(paths)
        read_count = indexed_count = removed_count = 0
        errors = list(initial_errors)
        seen: set[str] = set()
        if deleted_relative is not None and _delete_note(connection, config.vault, deleted_relative):
            removed_count += 1
        for note_path in paths:
            relative = _relative_path(config.vault, note_path)
            if relative is None:
                continue
            seen.add(relative)
            try:
                metadata = note_path.stat(follow_symlinks=False)
            except OSError as error:
                errors.append(f"stat:{relative}:{error.__class__.__name__}")
                continue
            prior = existing.get(relative)
            if prior == (metadata.st_mtime_ns, metadata.st_size):
                continue
            try:
                note = read_indexed_note(config.vault, note_path, metadata.st_mtime_ns, metadata.st_size)
                _upsert_note(connection, config.vault, note)
            except (OSError, UnicodeError, sqlite3.DatabaseError) as error:
                errors.append(f"read:{relative}:{error.__class__.__name__}")
                continue
            read_count += 1
            indexed_count += 1
        if full_sync:
            for relative in sorted(set(existing).difference(seen)):
                if _delete_note(connection, config.vault, relative):
                    removed_count += 1
        set_index_state(connection, "last_sync_attempt_at", timestamp)
        set_index_state(connection, "last_error", ";".join(errors[:3]))
        if not errors:
            set_index_state(connection, "last_successful_sync_at", timestamp)
    return IndexSyncResult(
        scanned_count, read_count, indexed_count, removed_count, len(errors), timestamp
    )


def rebuild_index(config: IngestConfig, now: datetime) -> IndexSyncResult:
    with open_database(config.database) as connection:
        ensure_index_schema(connection)
        connection.execute("DELETE FROM notes_fts")
        connection.execute("DELETE FROM notes_fts_trigram")
        connection.execute("DELETE FROM note_urls")
        connection.execute("DELETE FROM notes_metadata")
    return sync_index(config, now)


def check_index(config: IngestConfig, full: bool = False) -> IndexCheckResult:
    with open_database(config.database) as connection:
        if not index_available(connection):
            raise IndexUnavailableError("fts-unavailable: rebuild the index")
        check_name = "integrity_check" if full else "quick_check"
        check = str(connection.execute(f"PRAGMA {check_name}").fetchone()[0])
        note_paths = tuple(
            str(row[0]) for row in connection.execute("SELECT note_path FROM notes_metadata")
        )
        note_count = len(note_paths)
        fts_count = int(connection.execute("SELECT COUNT(*) FROM notes_fts").fetchone()[0])
        url_count = int(connection.execute("SELECT COUNT(*) FROM note_urls").fetchone()[0])
    missing_paths = sum(not (config.vault / value).is_file() for value in note_paths)
    return IndexCheckResult(note_count, fts_count, url_count, missing_paths, check)


def _index_paths(
    config: IngestConfig, path: Path | None
) -> tuple[tuple[Path, ...], bool, tuple[str, ...], str | None]:
    if path is not None:
        relative = _relative_path(config.vault, path)
        if relative is None:
            return (), False, ("path-outside-index-scope",), None
        if path.is_file():
            return (path,), False, (), None
        return (), False, (), relative
    notes: list[Path] = []
    errors: list[str] = []
    try:
        for candidate in config.vault.rglob("*.md"):
            if candidate.is_symlink() or _relative_path(config.vault, candidate) is None:
                continue
            notes.append(candidate)
    except OSError as error:
        errors.append(f"enumerate:{error.__class__.__name__}")
    return tuple(sorted(notes)), True, tuple(errors), None


def _relative_path(vault: Path, path: Path) -> str | None:
    try:
        relative = path.resolve(strict=False).relative_to(vault.resolve()).as_posix()
    except (OSError, ValueError):
        return None
    parts = Path(relative).parts
    if path.suffix.lower() != ".md" or any(part in EXCLUDED_FOLDERS for part in parts):
        return None
    return relative


def _existing_records(connection: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    rows = connection.execute("SELECT note_path, mtime_ns, size_bytes FROM notes_metadata").fetchall()
    return {str(path): (int(mtime), int(size)) for path, mtime, size in rows}


def _upsert_note(connection: sqlite3.Connection, vault: Path, note: IndexedNote) -> None:
    connection.execute("SAVEPOINT note_upsert")
    try:
        row = connection.execute(
            "SELECT note_id FROM notes_metadata WHERE note_path = ?", (note.note_path,)
        ).fetchone()
        values = _note_values(note)
        if row is None:
            cursor = connection.execute(
                "INSERT INTO notes_metadata (note_path, mtime_ns, size_bytes, content_hash, "
                "title, domain, category, resource_type, project_id, related_projects, "
                "source_repository, ownership, keywords, use_when, status, source_verification, "
                "aliases, summary, search_card, headings, body) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
            if cursor.lastrowid is None:
                raise sqlite3.DatabaseError("missing inserted note id")
            note_id = cursor.lastrowid
        else:
            note_id = int(row[0])
            connection.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            connection.execute("DELETE FROM notes_fts_trigram WHERE note_id = ?", (note_id,))
            connection.execute("DELETE FROM note_urls WHERE note_id = ?", (note_id,))
            connection.execute(
                "UPDATE notes_metadata SET mtime_ns=?, size_bytes=?, content_hash=?, title=?, "
                "domain=?, category=?, resource_type=?, project_id=?, related_projects=?, "
                "source_repository=?, ownership=?, keywords=?, use_when=?, status=?, "
                "source_verification=?, aliases=?, summary=?, search_card=?, headings=?, "
                "body=? WHERE note_id=?",
                (*values[1:], note_id),
            )
        connection.execute("DELETE FROM known_urls WHERE note_path = ?", (str(vault / note.note_path),))
        connection.executemany(
            "INSERT INTO note_urls (note_id, normalized_url) VALUES (?, ?)",
            ((note_id, url) for url in note.urls),
        )
        connection.executemany(
            "INSERT OR IGNORE INTO known_urls (url, note_path) VALUES (?, ?)",
            ((url, str(vault / note.note_path)) for url in note.urls),
        )
        connection.execute(
            "INSERT INTO notes_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (note_id, note.title, note.aliases, note.keywords, note.use_when, note.summary,
             note.search_card, note.headings, note.body),
        )
        connection.execute(
            "INSERT INTO notes_fts_trigram VALUES (?, ?, ?, ?, ?)",
            (note_id, _compact(note.title), _compact(note.aliases), _compact(note.keywords),
             _compact(note.summary)),
        )
    except sqlite3.DatabaseError:
        connection.execute("ROLLBACK TO note_upsert")
        connection.execute("RELEASE note_upsert")
        raise
    connection.execute("RELEASE note_upsert")


def _delete_note(connection: sqlite3.Connection, vault: Path, relative: str) -> bool:
    row = connection.execute(
        "SELECT note_id FROM notes_metadata WHERE note_path = ?", (relative,)
    ).fetchone()
    if row is None:
        return False
    note_id = int(row[0])
    connection.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
    connection.execute("DELETE FROM notes_fts_trigram WHERE note_id = ?", (note_id,))
    connection.execute("DELETE FROM note_urls WHERE note_id = ?", (note_id,))
    connection.execute("DELETE FROM known_urls WHERE note_path = ?", (str(vault / relative),))
    connection.execute("DELETE FROM notes_metadata WHERE note_id = ?", (note_id,))
    return True


def _note_values(note: IndexedNote) -> tuple[str | int, ...]:
    return (
        note.note_path, note.mtime_ns, note.size_bytes, note.content_hash, note.title, note.domain,
        note.category, note.resource_type, note.project_id, note.related_projects,
        note.source_repository, note.ownership, note.keywords, note.use_when, note.status,
        note.source_verification, note.aliases, note.summary, note.search_card, note.headings,
        note.body,
    )


def _compact(text: str) -> str:
    return "".join(text.split())
